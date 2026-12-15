import io
import json
import zipfile
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.accounts import AccountError, AccountService, AuthSettings
from app.main import create_app
from app.password_reset import SQLitePasswordResetStore

API = '/api/v1'
OLD_PASSWORD = 'old-test-passphrase'
NEW_PASSWORD = 'new-test-passphrase'
REQUEST = API + '/auth/password/request'
CONFIRM = API + '/auth/password/reset'
FEEDBACK = API + '/feedback'
FEEDBACK_BODY = {'subject': '  Проблема с задачей  ', 'message': '  Подробное описание проблемы с задачей.  '}


class FakeMailer:
    configured = True

    def __init__(self):
        self.sent = []
        self.failed_delivery = False

    def send_code(self, email, code):
        if self.failed_delivery:
            raise RuntimeError('Synthetic SMTP failure')
        self.sent.append((email, code))


def email():
    return f'account-{uuid4().hex}@example.org'


def bearer(token):
    return {'Authorization': f'Bearer {token}'}


def request_code(client, address):
    return client.post(REQUEST, json={'email': address})


def confirm(client, address, code):
    return client.post(CONFIRM, json={'email': address, 'code': code, 'newPassword': NEW_PASSWORD})


def login(client, address, password):
    return client.post(API + '/auth/login', json={'email': address, 'password': password})


@pytest.fixture
def support(engine, tmp_path):
    runtime = create_engine(engine.url, connect_args={'options': '-c role=planner_app'})
    mailer = FakeMailer()
    settings = AuthSettings(secret_path=tmp_path / 'jwt.key', database_path=tmp_path / 'must-not-exist.sqlite3',
                            attachment_path=tmp_path / 'attachments', smtp_host='', cookie_secure=False)
    app = create_app(settings, postgres_engine=runtime, mailer=mailer)
    owners = []
    try:
        with TestClient(app) as client:
            def register():
                address = email()
                response = client.post(API + '/auth/register', json={
                    'email': address, 'password': OLD_PASSWORD, 'firstName': 'Test', 'lastName': 'Account',
                })
                assert response.status_code == 201, response.text
                auth = response.json()
                owners.append(auth['user']['id'])
                return address, auth['user']['id'], auth['accessToken'], response.cookies['refresh_token']

            yield client, mailer, register
        assert not settings.database_path.exists()
    finally:
        runtime.dispose()
        with engine.begin() as db:
            for owner in owners:
                db.execute(text('DELETE FROM planner.users WHERE id=:id'), {'id': owner})


def test_refresh_retry_requires_same_attempt_and_expires(support, engine):
    client, _, register = support
    _, owner, _, original = register()
    path = API + '/auth/refresh'
    attempt = {'Cookie': f'refresh_token={original}', 'Idempotency-Key': uuid4().hex}
    issued = client.post(path, headers=attempt)
    assert issued.status_code == 200
    replacement = issued.cookies['refresh_token']
    assert replacement != original

    for token in (original, replacement):
        retry = client.post(path, headers=attempt | {'Cookie': f'refresh_token={token}'})
        assert retry.status_code == 200
        assert retry.cookies['refresh_token'] == replacement
        assert retry.json()['user']['id'] == owner
    assert client.post(path, headers={'Cookie': attempt['Cookie']}).status_code == 401
    assert client.post(path, headers=attempt | {'Idempotency-Key': uuid4().hex}).status_code == 401

    with engine.begin() as db:
        db.execute(text('UPDATE planner.sessions SET refresh_retry_until=now() WHERE user_id=:id'), {'id': owner})
    assert client.post(path, headers=attempt).status_code == 401
    assert client.post(path, headers=attempt | {'Cookie': f'refresh_token={replacement}'}).status_code == 200


def test_parallel_refresh_retries_return_one_replacement(support):
    client, _, register = support
    _, _, _, original = register()
    accounts = client.app.state.accounts
    attempt_key = uuid4().hex
    with ThreadPoolExecutor(max_workers=2) as pool:
        tokens = list(pool.map(lambda _: accounts.refresh(original, attempt_key)[1], range(2)))
    assert tokens[0] == tokens[1] != original

    attempt = {'Cookie': f'refresh_token={original}', 'Idempotency-Key': attempt_key}
    assert client.post(API + '/auth/logout', headers=attempt).status_code == 204
    assert client.post(API + '/auth/refresh', headers=attempt).status_code == 401


def test_recovery_changes_password_and_revokes_every_device(support, engine):
    client, mailer, register = support
    address, owner, first_access, first_refresh = register()
    second = login(client, address, OLD_PASSWORD)
    assert second.status_code == 200, second.text
    second_access, second_refresh = second.json()['accessToken'], second.cookies['refresh_token']
    task = client.post(API + '/tasks', headers=bearer(first_access), json={'title': 'Сохраняемая задача'})
    assert task.status_code == 201, task.text
    with engine.begin() as db:
        db.execute(text("""
            UPDATE planner.users SET failed_login_count=5, locked_until=now() + interval '5 minutes' WHERE id=:id
        """), {'id': owner})

    requested = request_code(client, address.upper())
    assert requested.status_code == 202, requested.text
    assert requested.json()['retryAfter'] == 60
    assert mailer.sent[0][0] == address
    code = mailer.sent[0][1]
    assert len(code) == 6 and code.isascii() and code.isdigit()
    with engine.connect() as db:
        saved = db.execute(text("""
            SELECT code_hash, EXTRACT(EPOCH FROM expires_at - created_at) AS ttl, delivered
            FROM planner.password_resets WHERE user_id=:owner
        """), {'owner': owner}).one()
    assert len(saved.code_hash) == 64 and saved.code_hash != code and saved.ttl == 600 and saved.delivered
    reset = confirm(client, address, code)
    assert reset.status_code == 204, reset.text
    assert 'refresh_token=' in reset.headers['set-cookie'] and 'Max-Age=0' in reset.headers['set-cookie']
    for access in (first_access, second_access):
        assert client.get(API + '/me', headers=bearer(access)).status_code == 401
    for refresh in (first_refresh, second_refresh):
        assert client.post(API + '/auth/refresh', headers={'Cookie': f'refresh_token={refresh}'}).status_code == 401
    assert confirm(client, address, code).status_code == 400
    assert login(client, address, OLD_PASSWORD).status_code == 401
    authenticated = login(client, address, NEW_PASSWORD)
    assert authenticated.status_code == 200, authenticated.text
    assert authenticated.json()['user']['id'] == owner
    headers = bearer(authenticated.json()['accessToken'])
    assert client.get(API + '/tasks/' + task.json()['id'], headers=headers).status_code == 200


def test_recovery_responses_do_not_disclose_account_or_delivery(support, engine, caplog):
    client, mailer, register = support
    address, owner, _, _ = register()
    mailer.failed_delivery = True
    known = request_code(client, address)
    missing = email()
    unknown = request_code(client, missing)
    assert known.status_code == unknown.status_code == 202
    assert known.json() == unknown.json()
    assert mailer.sent == []
    with engine.connect() as db:
        saved = db.execute(text("""
            SELECT delivered, used_at FROM planner.password_resets WHERE user_id=:owner
        """), {'owner': owner}).one()
    assert not saved.delivered and saved.used_at is not None
    known = confirm(client, address, '000000')
    unknown = confirm(client, missing, '000000')
    assert known.status_code == unknown.status_code == 400
    assert known.json() == unknown.json()
    assert address not in caplog.text and 'Synthetic SMTP failure' not in caplog.text
    mailer.configured = False
    assert request_code(client, address).status_code == request_code(client, missing).status_code == 503


def test_expired_code_and_five_wrong_guesses(support, engine):
    client, mailer, register = support
    expired_email, expired_owner, _, _ = register()
    active_email, active_owner, _, _ = register()
    assert request_code(client, expired_email).status_code == 202
    assert request_code(client, active_email).status_code == 202
    with engine.begin() as db:
        db.execute(text("""
            UPDATE planner.password_resets
            SET created_at=now() - interval '11 minutes', expires_at=now() - interval '1 minute'
            WHERE user_id=:owner
        """), {'owner': expired_owner})
    assert confirm(client, expired_email, mailer.sent[0][1]).status_code == 400

    active_code = mailer.sent[1][1]
    wrong = '000000' if active_code != '000000' else '111111'
    assert confirm(client, expired_email, active_code).status_code == 400
    for _ in range(5):
        assert confirm(client, active_email, wrong).status_code == 400
    assert confirm(client, active_email, active_code).status_code == 400
    with engine.connect() as db:
        assert db.scalar(text('SELECT attempts FROM planner.password_resets WHERE user_id=:owner'),
                         {'owner': active_owner}) == 5
    assert login(client, active_email, OLD_PASSWORD).status_code == 200


def test_reissue_and_cooldown_are_atomic_across_concurrent_requests(support, engine):
    client, mailer, register = support
    address, _, _, _ = register()
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: request_code(client, address).status_code, range(2)))
    assert sorted(responses) == [202, 429]
    assert len(mailer.sent) == 1
    first = mailer.sent[0][1]
    key = client.app.state.password_resets.digest(f'request:email:{address}')

    for expected in (202, 202, 429):
        with engine.begin() as db:
            db.execute(text('UPDATE planner.password_reset_limits SET next_allowed=window_start WHERE key=:key'),
                       {'key': key})
        assert request_code(client, address).status_code == expected
    assert len(mailer.sent) == 3
    second_to_last, last = [code for _, code in mailer.sent[1:]]
    assert second_to_last != first and last != second_to_last
    assert confirm(client, address, second_to_last).status_code == 400
    assert confirm(client, address, last).status_code == 204


def test_ip_limit_counts_unknown_addresses_and_cleans_expired_buckets(support, engine):
    client, mailer, _ = support
    for _ in range(20):
        assert request_code(client, email()).status_code == 202
    assert request_code(client, email()).status_code == 429
    assert mailer.sent == []
    limit_key = client.app.state.password_resets.digest('request:ip:testclient')
    with engine.begin() as db:
        db.execute(text("""
            UPDATE planner.password_reset_limits
            SET window_start=now() - interval '2 hours', next_allowed=now() - interval '2 hours'
            WHERE key=:key
        """), {'key': limit_key})
        db.execute(text("""
            INSERT INTO planner.password_reset_limits (key, window_start, count, next_allowed)
            VALUES (repeat('f', 64), now() - interval '2 hours', 1, now() - interval '2 hours')
        """))
    assert request_code(client, email()).status_code == 202
    with engine.connect() as db:
        assert db.scalar(text("SELECT count(*) FROM planner.password_reset_limits WHERE key=repeat('f', 64)")) == 0


def test_password_reset_can_only_commit_once(support, engine):
    client, mailer, register = support
    address, owner, _, _ = register()
    assert request_code(client, address).status_code == 202
    code = mailer.sent[0][1]
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(lambda _: confirm(client, address, code).status_code, range(2)))
    assert sorted(responses) == [204, 400]
    with engine.connect() as db:
        assert db.scalar(text('SELECT used_at FROM planner.password_resets WHERE user_id=:owner'),
                         {'owner': owner}) is not None


def test_failed_confirmation_rolls_back_password_and_session_revocation(support, monkeypatch):
    client, mailer, register = support
    address, _, access, _ = register()
    assert request_code(client, address).status_code == 202
    code = mailer.sent[0][1]
    store = client.app.state.password_resets.store

    def fail(*args):
        raise RuntimeError('Synthetic write failure')

    with monkeypatch.context() as scenario:
        scenario.setattr(store, 'mark_used', fail)
        assert confirm(client, address, code).status_code == 500
    assert client.get(API + '/me', headers=bearer(access)).status_code == 200
    assert login(client, address, OLD_PASSWORD).status_code == 200
    assert confirm(client, address, code).status_code == 204


def test_feedback_validates_and_isolates_account_data_and_cascades_on_deletion(support, engine):
    client, _, register = support
    _, owner, first, _ = register()
    _, other, second, _ = register()
    assert client.post(FEEDBACK, json=FEEDBACK_BODY).status_code == 401
    assert client.post(FEEDBACK, headers=bearer(first), json=FEEDBACK_BODY | {'userId': other}).status_code == 422
    assert client.post(FEEDBACK, headers=bearer(first), json=FEEDBACK_BODY | {'subject': '  x '}).status_code == 422
    first_response = client.post(FEEDBACK, headers=bearer(first), json=FEEDBACK_BODY)
    second_response = client.post(FEEDBACK, headers=bearer(second), json=FEEDBACK_BODY | {'subject': 'Чужая тема'})
    assert first_response.status_code == second_response.status_code == 201
    feedback = first_response.json()
    assert isinstance(feedback['createdAt'], (int, float))
    assert client.post(FEEDBACK, headers=bearer(first), json=FEEDBACK_BODY).status_code == 429

    with engine.connect() as db:
        row = db.execute(text('SELECT user_id::text, subject, message FROM planner.feedback WHERE id=:id'),
                         {'id': feedback['id']}).one()
    assert tuple(row) == (owner, FEEDBACK_BODY['subject'].strip(), FEEDBACK_BODY['message'].strip())
    export = client.get(API + '/me/export', headers=bearer(first))
    assert export.status_code == 200
    with zipfile.ZipFile(io.BytesIO(export.content)) as archive:
        content = json.loads(archive.read('planner.json'))
    assert [item['id'] for item in content['feedback']] == [feedback['id']]
    assert 'password_resets' not in content and 'password_reset_limits' not in content

    assert client.request('DELETE', API + '/me', headers=bearer(first), json={'password': OLD_PASSWORD}).status_code == 204
    with engine.connect() as db:
        assert db.scalar(text('SELECT count(*) FROM planner.feedback WHERE user_id=:owner'), {'owner': owner}) == 0
        assert db.scalar(text('SELECT count(*) FROM planner.feedback WHERE user_id=:owner'), {'owner': other}) == 1


def test_concurrent_feedback_is_throttled_per_account(support):
    client, _, register = support
    _, _, token, _ = register()
    with ThreadPoolExecutor(max_workers=2) as pool:
        responses = list(pool.map(
            lambda _: client.post(FEEDBACK, headers=bearer(token), json=FEEDBACK_BODY).status_code, range(2)))
    assert sorted(responses) == [201, 429]


def test_password_reset_and_feedback_roles_use_least_privilege(engine):
    with engine.connect() as db:
        for table in ('password_resets', 'password_reset_limits', 'feedback'):
            assert db.scalar(text("SELECT has_table_privilege('planner_app', :table, 'INSERT')"),
                             {'table': f'planner.{table}'})
            assert not db.scalar(text("SELECT has_table_privilege('planner_analyst', :table, 'SELECT')"),
                                 {'table': f'planner.{table}'})
        assert not db.scalar(text("SELECT has_table_privilege('planner_app', 'planner.feedback', 'UPDATE')"))
        assert not db.scalar(text("SELECT has_table_privilege('planner_app', 'planner.feedback', 'DELETE')"))
        assert not db.scalar(text("SELECT has_table_privilege('planner_app', 'planner.password_resets', 'DELETE')"))


def test_confirmation_rate_bucket_handles_out_of_order_requests(support, tmp_path):
    client, _, _ = support
    accounts = AccountService(AuthSettings(database_path=tmp_path / 'local.sqlite3', secret_path=tmp_path / 'local.key'))
    accounts.initialize()
    sqlite = SQLitePasswordResetStore(accounts)
    sqlite.initialize()
    postgres = client.app.state.password_resets.store
    key = uuid4().hex * 2
    for store in (sqlite, postgres):
        with store.transaction() as db:
            store.consume_limits(db, [(key, 2, 0)], 10_001)
        with store.transaction() as db:
            store.consume_limits(db, [(key, 2, 0)], 10_000)
        with pytest.raises(AccountError) as limited, store.transaction() as db:
            store.consume_limits(db, [(key, 2, 0)], 10_002)
        assert limited.value.status == 429
