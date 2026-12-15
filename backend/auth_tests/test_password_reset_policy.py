from contextlib import contextmanager
from types import SimpleNamespace
from unittest.mock import Mock

import pytest

from app.accounts import AccountError
from app.password_reset import PasswordResetService, ResetConfirm, rate_limited


class FakeStore:
    previous = None
    saved = None

    def __init__(self):
        self.consume_limits = Mock()
        self.lock_user = Mock(return_value='owner')

    @contextmanager
    def transaction(self):
        yield 'transaction'

    def get_challenge(self, db, user_id):
        return self.previous

    def save_challenge(self, db, owner, identifier, digest, created_at, expires_at):
        self.saved = identifier, digest, created_at, expires_at


@pytest.fixture
def recovery():
    store = FakeStore()
    mailer = Mock(configured=True)
    accounts = SimpleNamespace(secret='synthetic-test-secret', hasher=Mock())
    return PasswordResetService(accounts, mailer, store=store)


def test_request_reserves_hashed_buckets_without_accessing_accounts(recovery):
    address = 'student@example.org'
    ip = '192.0.2.10'
    requested_at = recovery.request_code(address, ip)
    recovery.store.consume_limits.assert_called_once_with('transaction', [
        (recovery.digest('request:email:' + address), 3, 60),
        (recovery.digest('request:ip:' + ip), 20, 0),
    ], requested_at)
    recovery.store.lock_user.assert_not_called()
    recovery.mailer.send_code.assert_not_called()


def test_throttled_confirmation_does_not_hash_or_lookup_user(recovery):
    recovery.store.consume_limits.side_effect = rate_limited()
    with pytest.raises(AccountError) as failure:
        recovery.confirm(ResetConfirm(email='student@example.org', code='123456',
                                      newPassword='synthetic-passphrase'), '192.0.2.10')
    assert failure.value.status == 429
    recovery.accounts.hasher.hash.assert_not_called()
    recovery.store.lock_user.assert_not_called()


def test_reissued_code_differs_even_if_random_draw_repeats(recovery, monkeypatch):
    monkeypatch.setattr('app.password_reset.time.time', lambda: 1000)
    monkeypatch.setattr('app.password_reset.secrets.randbelow', lambda bound: 123456 if bound == 1_000_000 else 0)
    recovery.store.previous = {
        'id': 'previous',
        'code_hash': recovery.digest('previous:123456'),
        'created_at': 900,
    }
    assert recovery.issue('student@example.org', 899) is None
    assert recovery.store.saved is None
    identifier, code = recovery.issue('student@example.org', 1000)
    assert code == '123457'
    assert recovery.store.saved == (identifier, recovery.digest(f'{identifier}:{code}'), 1000, 1600)
