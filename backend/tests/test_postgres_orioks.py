import io
import json
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta
from threading import Event
from urllib.error import HTTPError
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text

from app.accounts import AccountError, AuthSettings
from app.main import create_app
from app.orioks_gateway import RemoteOrioksClient
from app.orioks_planner import MOSCOW
from services.orioks.app import create_app as create_gateway
from services.orioks.upstream import UpstreamError
from tests.test_schedule_proposals import FakeAI

API = '/api/v1'
ORIOKS = API + '/orioks'
PLAN = ORIOKS + '/planning'
TOKEN = 'T' * 32
ORI_PASSWORD = 'Only-a-synthetic-Orioks-password'
PLANNER_PASSWORD = 'synthetic-planner-password'
STUDENT = 'Тестовое имя из ОРИОКС'


class FakeUniversity:
    def __init__(self):
        next_week = date.today() + timedelta(weeks=1)
        self.start = next_week - timedelta(days=next_week.weekday())
        self.end = self.start + timedelta(weeks=12, days=6)
        self.event_week = 1
        self.event_grade = None
        self.failure = None
        self.calls = []
        self.entered = None
        self.release = None
        self.nested = False

    def get(self, path, *, token=None, credentials=None, deadline=None, method='GET'):
        self.calls.append((method, '/student/tokens' if method == 'DELETE' else path))
        if path == '/auth':
            assert credentials == ('student', ORI_PASSWORD)
            if self.failure == '/auth':
                raise UpstreamError(400, 'ORIOKS_AUTH_FAILED', 'Неверный логин или пароль')
            if self.entered:
                self.entered.set()
                assert self.release.wait(5)
            return {'token': TOKEN}
        assert token == TOKEN
        if self.failure in (path, '*'):
            raise UpstreamError(503, 'ORIOKS_UNAVAILABLE', 'Подставной университет недоступен')
        if method == 'DELETE':
            return {'revoked': True}
        if path == '/student':
            return {'full_name': STUDENT, 'group': 'ПИН-31', 'year': '2026-2027', 'semester': 1,
                    'record_book_id': 'confidential-unneeded-record'}
        if path == '/student/disciplines':
            return [{'id': 42, 'name': 'Базы данных', 'max_grade': 100}]
        if path.endswith('/events'):
            return [dict(alias='ЛР.1', name='Реляционная модель', type='Лабораторная работа', week=self.event_week, max_grade=10, current_grade=self.event_grade),
                    dict(alias='КР.1', name='Тест', type='Контрольная', week=2, max_grade=10)]
        if path == '/schedule':
            return dict(semester_start=str(self.start), session_start=str(self.end + timedelta(days=1)) if self.end else None)
        if path == '/schedule/groups':
            return [{'id': 27, 'name': 'ПИН-31 (ИПОВС-31)'}]
        if path == '/schedule/timetable':
            return {'1': ['09:00', '10:30'], '2': ['10:40', '12:10'], '3': ['12:20', '13:50']}
        assert path == '/schedule/groups/27'
        lab = dict(name='Базы данных', type='Лаб', teacher='Учебный преподаватель', location='101')
        lecture = dict(name='Лекция по алгоритмам', type='Лекция', teacher='Другой преподаватель')
        if self.nested:
            return {str(week): {'wednesday': {'1': lab, '2': lab, '3': lecture}} for week in (0, 2)}
        return [dict(lesson, day=2, **{'class': pair}, week=0, week_recurrence=2)
                for pair, lesson in ((1, lab), (2, lab), (3, lecture), (5, dict(lab, name='Неизвестное время (2 пары)')))]


class GatewayTransport:
    """Route the HTTP client through the real gateway ASGI app without networking."""
    def __init__(self, gateway):
        self.gateway = gateway

    def open(self, request, *, timeout):
        response = self.gateway.post(request.selector, headers=dict(request.header_items()), content=request.data)
        if response.is_error:
            raise HTTPError(request.full_url, response.status_code, 'Gateway response', response.headers,
                            io.BytesIO(response.content))
        return io.BytesIO(response.content)


@pytest.fixture
def orioks(engine, tmp_path):
    upstream, ai = FakeUniversity(), FakeAI()
    gateway = RemoteOrioksClient('http://orioks.test', 'gateway-test-only-key')
    runtime = create_engine(engine.url, connect_args={'options': '-c role=planner_app'})
    settings = AuthSettings(secret_path=tmp_path / 'jwt.key', orioks_key_path=tmp_path / 'orioks.key',
                            database_path=tmp_path / 'must-not-exist.sqlite3', attachment_path=tmp_path / 'attachments')
    users = []
    try:
        with TestClient(create_gateway('gateway-test-only-key', upstream)) as http_gateway:
            gateway.opener = GatewayTransport(http_gateway)
            with TestClient(create_app(settings, postgres_engine=runtime, orioks_client=gateway, ai_client=ai)) as client:
                def register():
                    response = client.post(API + '/auth/register', json=dict(email=f'orioks-{uuid4().hex}@example.org',
                                           password=PLANNER_PASSWORD, firstName='Test', lastName='User'))
                    assert response.status_code == 201, response.text
                    auth = response.json()
                    user = auth['user']['id']
                    users.append(user)
                    return {'Authorization': 'Bearer ' + auth['accessToken']}, user

                yield client, upstream, ai, register
        assert not settings.database_path.exists()
    finally:
        runtime.dispose()
        with engine.begin() as db:
            for user in users:
                db.execute(text('DELETE FROM planner.users WHERE id=:user'), {'user': user})


def connect(client, auth):
    return client.post(ORIOKS + '/connection', headers=auth, json={'login': 'student', 'password': ORI_PASSWORD})


def initialise(client, upstream, auth):
    assert connect(client, auth).status_code == 200
    assert client.post(PLAN + '/schedule', headers=auth).status_code == 200
    return settings(client, upstream, auth)


def settings(client, upstream, auth, *, exclusions=()):
    body = dict(semesterStart=str(upstream.start), semesterEnd=str(upstream.end or upstream.start + timedelta(weeks=12)),
                rules=[dict(disciplineId=42, excludedDates=list(exclusions))])
    response = client.put(PLAN, headers=auth, json=body)
    assert response.status_code == 200, response.text
    return preview(client, auth)


def preview(client, auth):
    response = client.post(PLAN + '/preview', headers=auth)
    assert response.status_code == 200, response.text
    return response.json()


def apply_body(draft, *, update=False):
    key = draft['items'][0]['eventKey']
    return dict(previewId=draft['previewId'], eventKeys=[key], updateEventKeys=[key] if update else [])


def calendar(client, upstream, auth):
    start = datetime.combine(upstream.start + timedelta(days=2), time(9), MOSCOW)
    end = start + timedelta(hours=6)
    response = client.get(API + '/calendar', headers=auth, params={'from': start.isoformat(), 'to': end.isoformat()})
    assert response.status_code == 200, response.text
    return response.json(), start, end


def test_pending_resume_encrypted_token_and_owner_binding(orioks, engine):
    client, upstream, _, register = orioks
    auth, owner = register()
    upstream.failure = '/schedule/groups'
    assert connect(client, auth).status_code == 503
    assert client.get(ORIOKS + '/connection', headers=auth).json()['snapshot'] is None
    assert client.get(ORIOKS + '/connection', headers=auth).json()['connected'] is True
    with engine.connect() as db:
        ciphertext = db.scalar(text('SELECT token_encrypted FROM planner.orioks_pending_connections WHERE user_id=:owner'), {'owner': owner})
    assert len(ciphertext) == 60 and TOKEN.encode() not in ciphertext and ORI_PASSWORD.encode() not in ciphertext
    with pytest.raises(AccountError) as error:
        client.app.state.orioks.decrypt(str(uuid4()), ciphertext)
    assert error.value.code == 'ORIOKS_KEY_UNAVAILABLE'
    upstream.failure = None
    result = client.post(ORIOKS + '/sync', headers=auth)
    assert result.status_code == 200 and result.json()['snapshot']['student']['group'] == 'ПИН-31'
    assert all(secret not in result.text for secret in (TOKEN, ORI_PASSWORD, 'confidential-unneeded-record'))
    with engine.connect() as db:
        row = db.execute(text('SELECT group_id, token_encrypted FROM planner.orioks_connections WHERE user_id=:owner'), {'owner': owner}).one()
        assert row.group_id == 27 and row.token_encrypted == ciphertext
        assert not db.scalar(text('SELECT count(*) FROM planner.orioks_pending_connections WHERE user_id=:owner'), {'owner': owner})
    assert upstream.calls.count(('GET', '/auth')) == 1


def test_sync_failure_keeps_last_complete_snapshot_assignments_and_lessons(orioks):
    client, upstream, _, register = orioks
    auth, _ = register()
    initialise(client, upstream, auth)
    old = client.post(ORIOKS + '/sync', headers=auth).json()['snapshot']
    old_assignments = client.get(API + '/assignments', headers=auth).json()
    old_lessons = calendar(client, upstream, auth)[0]['lessons']
    upstream.event_week = 5
    upstream.failure = '/schedule/groups/27'
    assert client.post(ORIOKS + '/sync', headers=auth).status_code == 503
    status = client.get(ORIOKS + '/connection', headers=auth).json()
    assert status['snapshot'] == old and status['lastError']
    assert client.get(API + '/assignments', headers=auth).json() == old_assignments
    assert calendar(client, upstream, auth)[0]['lessons'] == old_lessons
    upstream.failure = None
    assert client.post(ORIOKS + '/sync', headers=auth).status_code == 200
    assignments = client.get(API + '/assignments', headers=auth).json()
    assert {row['externalId'] for row in assignments} == {row['externalId'] for row in old_assignments}
    assert {row['week'] for row in assignments} == {2, 5}


@pytest.mark.parametrize('nested', [False, True])
def test_schedule_preview_import_and_replay_without_duplicate_tasks(orioks, nested):
    client, upstream, _, register = orioks
    upstream.nested = nested
    auth, _ = register()
    draft = initialise(client, upstream, auth)
    first = draft['items'][0]
    assert first['deadlineSource'] == 'SCHEDULE_RULE'
    assert datetime.fromisoformat(first['plannedDueAt']) == datetime.combine(upstream.start + timedelta(days=2), time(12, 10), MOSCOW)
    assert not client.get(API + '/tasks', headers=auth).json()
    lesson_data, _, _ = calendar(client, upstream, auth)
    assert len(lesson_data['lessons']) == 3 and not lesson_data['scheduleItems']
    assert any(lesson['title'] == 'Лекция по алгоритмам' for lesson in lesson_data['lessons'])
    first_response = client.post(PLAN + '/apply', headers=auth, json=apply_body(draft))
    assert first_response.status_code == 200, first_response.text
    assert first_response.json()['createdCount'] == 1
    assert client.post(PLAN + '/apply', headers=auth, json=apply_body(draft)).json() == first_response.json()
    task, = client.get(API + '/tasks', headers=auth).json()
    assert task['source'] == 'ORIOKS' and task['durationMinutes'] is None
    assert task['orioks']['plannedDueAt'] == first['plannedDueAt']
    assert datetime.fromisoformat(task['deadline']) == datetime.fromisoformat(first['deadline'])
    assert not calendar(client, upstream, auth)[0]['scheduleItems']


def test_explicit_update_respects_task_edits_and_uses_new_deadline(orioks):
    client, upstream, _, register = orioks
    auth, _ = register()
    draft = initialise(client, upstream, auth)
    task_id, = client.post(PLAN + '/apply', headers=auth, json=apply_body(draft)).json()['taskIds']
    task_route = API + '/tasks/' + task_id
    manual = dict(title='Личное название', description='Личные заметки', durationMinutes=35,
                  deadline=(datetime.combine(upstream.start, time(12), MOSCOW) + timedelta(days=4)).isoformat())
    assert client.patch(task_route, headers=auth, json=manual).status_code == 200
    upstream.event_week = 5
    assert client.post(ORIOKS + '/sync', headers=auth).status_code == 200
    next_draft = preview(client, auth)
    assert next_draft['items'][0]['eventKey'] == draft['items'][0]['eventKey']
    assert next_draft['items'][0]['existingTaskId'] == task_id
    assert client.post(PLAN + '/apply', headers=auth, json=apply_body(next_draft)).json()['skippedCount'] == 1
    assert client.get(task_route, headers=auth).json()['orioks']['deadlineSource'] == 'MANUAL'
    next_draft = preview(client, auth)
    assert client.patch(task_route, headers=auth, json={'description': 'Последняя правка'}).status_code == 200
    stale = client.post(PLAN + '/apply', headers=auth, json=apply_body(next_draft, update=True))
    assert stale.status_code == 409 and stale.json()['error']['code'] == 'PREVIEW_CHANGED'
    next_draft = preview(client, auth)
    result = client.post(PLAN + '/apply', headers=auth, json=apply_body(next_draft, update=True))
    assert result.status_code == 200 and result.json()['updatedCount'] == 1
    task = client.get(task_route, headers=auth).json()
    assert task['title'] == manual['title'] and task['description'] == 'Последняя правка' and task['durationMinutes'] == 35
    assert datetime.fromisoformat(task['deadline']) == datetime.fromisoformat(next_draft['items'][0]['deadline'])


def test_stale_rejected_and_foreign_previews_have_no_effect(orioks):
    client, upstream, _, register = orioks
    auth, _ = register()
    stranger, _ = register()
    draft = initialise(client, upstream, auth)
    body = apply_body(draft)
    decision = {'previewId': draft['previewId']}
    assert client.get(ORIOKS + '/connection', headers=stranger).json()['connected'] is False
    assert client.post(PLAN + '/apply', headers=stranger, json=body).status_code == 409
    assert client.post(PLAN + '/reject', headers=stranger, json=decision).status_code == 409
    assert not calendar(client, upstream, stranger)[0]['lessons']
    upstream.event_week = 5
    assert client.post(ORIOKS + '/sync', headers=auth).status_code == 200
    assert client.post(PLAN + '/apply', headers=auth, json=body).json()['error']['code'] == 'PREVIEW_CHANGED'
    fresh = preview(client, auth)
    assert client.post(PLAN + '/reject', headers=auth, json={'previewId': fresh['previewId']}).status_code == 204
    assert client.post(PLAN + '/apply', headers=auth, json=apply_body(fresh)).json()['error']['code'] == 'PREVIEW_DECIDED'
    assert not client.get(API + '/tasks', headers=auth).json()


def test_parallel_connection_and_confirmation_serialise_per_owner(orioks):
    client, upstream, _, register = orioks
    auth, _ = register()
    upstream.entered, upstream.release = Event(), Event()
    with ThreadPoolExecutor(max_workers=2) as pool:
        first = pool.submit(connect, client, auth)
        try:
            assert upstream.entered.wait(5)
            assert connect(client, auth).json()['error']['code'] == 'ORIOKS_BUSY'
        finally:
            upstream.release.set()
        assert first.result().status_code == 200
        assert client.post(PLAN + '/schedule', headers=auth).status_code == 200
        body = apply_body(settings(client, upstream, auth))
        responses = list(pool.map(lambda _: client.post(PLAN + '/apply', headers=auth, json=body), range(2)))
    assert responses[0].status_code == responses[1].status_code == 200
    assert responses[0].json() == responses[1].json()
    assert len(client.get(API + '/tasks', headers=auth).json()) == 1


def test_invalid_task_in_batch_rolls_back_other_tasks(orioks):
    client, upstream, _, register = orioks
    auth, _ = register()
    draft = initialise(client, upstream, auth)
    keys = [item['eventKey'] for item in draft['items']]
    body = dict(previewId=draft['previewId'], eventKeys=keys, overrides=[dict(
        eventKey=keys[-1], plannedDate=str(upstream.end), deadlineDate=str(upstream.start),
    )])
    assert client.post(PLAN + '/apply', headers=auth, json=body).status_code == 422
    assert not client.get(API + '/tasks', headers=auth).json()
    assert client.post(PLAN + '/apply', headers=auth, json=apply_body(draft)).json()['createdCount'] == 1


@pytest.mark.parametrize('status', ['DONE', 'CANCELLED'])
def test_assignments_link_imported_task_and_exclude_closed(orioks, status):
    client, upstream, _, register = orioks
    auth, _ = register()
    draft = initialise(client, upstream, auth)

    def links():
        return {row['externalId']: row['taskId'] for row in client.get(API + '/assignments', headers=auth).json()}

    lab, exam = [item['eventKey'] for item in draft['items']]
    assert links() == {lab: None, exam: None}
    task_id, = client.post(PLAN + '/apply', headers=auth, json=apply_body(draft)).json()['taskIds']
    assert links() == {lab: task_id, exam: None}
    assert client.patch(API + '/tasks/' + task_id, headers=auth, json={'status': status}).is_success
    assert links() == {exam: None}


@pytest.mark.parametrize('grade', [0, 5])
def test_graded_event_is_not_imported_or_listed_as_open(orioks, grade):
    client, upstream, _, register = orioks
    upstream.event_grade = grade
    auth, _ = register()
    draft = initialise(client, upstream, auth)
    item = draft['items'][0]
    assert item['grade'] == grade and not item['selectedByDefault']
    result = client.post(PLAN + '/apply', headers=auth, json=apply_body(draft))
    assert result.status_code == 200
    assert result.json()['createdCount'] == 0 and result.json()['skippedCount'] == 1
    assert not client.get(API + '/tasks', headers=auth).json()
    assert all(assignment['title'] != 'Реляционная модель' for assignment in client.get(API + '/assignments', headers=auth).json())


def test_unknown_semester_end_waits_for_settings_before_publishing_real_intervals(orioks):
    client, upstream, _, register = orioks
    upstream.end = None
    auth, _ = register()
    assert connect(client, auth).status_code == 200
    assert client.post(PLAN + '/schedule', headers=auth).status_code == 200
    assert not calendar(client, upstream, auth)[0]['lessons']
    settings(client, upstream, auth)
    lessons = calendar(client, upstream, auth)[0]['lessons']
    assert len(lessons) == 3 and all('Неизвестное время' not in lesson['title'] for lesson in lessons)


def test_failed_connect_attempts_are_limited_across_requests(orioks):
    client, upstream, _, register = orioks
    auth, _ = register()
    upstream.failure = '/auth'
    for _ in range(5):
        assert connect(client, auth).json()['error']['code'] == 'ORIOKS_AUTH_FAILED'
    assert connect(client, auth).status_code == 429
    assert upstream.calls.count(('GET', '/auth')) == 5


def test_lessons_and_imported_deadlines_reach_ai_without_credentials(orioks):
    client, upstream, ai, register = orioks
    auth, _ = register()
    body = apply_body(initialise(client, upstream, auth))
    task_id, = client.post(PLAN + '/apply', headers=auth, json=body).json()['taskIds']
    _, start, end = calendar(client, upstream, auth)
    request = dict(taskId=task_id, windowFrom=start.isoformat(), windowUntil=end.isoformat())
    first = client.post(API + '/ai/schedule-proposals', headers=auth, json=request)
    assert first.status_code == 201, first.text
    assert first.json()['result']['durationEstimates'] == [{'taskId': task_id, 'durationMinutes': 30}]
    assert client.get(API + '/tasks/' + task_id, headers=auth).json()['durationMinutes'] is None
    task = client.patch(API + '/tasks/' + task_id, headers=auth, json={'durationMinutes': 30}).json()
    response = client.post(API + '/ai/schedule-proposals', headers=auth, json=request)
    assert response.status_code == 201, response.text
    assert datetime.fromisoformat(response.json()['result']['items'][0]['startAt']) >= start + timedelta(hours=4, minutes=50)
    context = ai.calls[-1]
    assert datetime.fromisoformat(context['tasks'][0]['deadline']) == datetime.fromisoformat(task['deadline'])
    assert len(context['busyIntervals']) == 3
    payload = json.dumps(context, ensure_ascii=False)
    assert all(secret not in payload for secret in (TOKEN, ORI_PASSWORD, STUDENT, 'Учебный преподаватель', 'Базы данных'))
    assert not calendar(client, upstream, auth)[0]['scheduleItems']


def test_imported_lesson_conflicts_with_preexisting_ai_draft(orioks):
    client, upstream, _, register = orioks
    auth, _ = register()
    assert connect(client, auth).status_code == 200
    task = client.post(API + '/tasks', headers=auth, json={'title': 'Personal task', 'durationMinutes': 45}).json()
    _, start, end = calendar(client, upstream, auth)
    draft = client.post(API + '/ai/schedule-proposals', headers=auth, json=dict(
        taskId=task['id'], windowFrom=start.isoformat(), windowUntil=end.isoformat(),
    )).json()
    assert client.post(PLAN + '/schedule', headers=auth).status_code == 200
    response = client.post(API + '/ai/proposals/' + draft['id'] + '/apply', headers=auth, json={})
    assert response.status_code == 409
    assert not calendar(client, upstream, auth)[0]['scheduleItems']


@pytest.mark.parametrize('outage, expected', [(False, 204), (True, 200)])
def test_disconnect_clears_derived_data_but_keeps_personal_tasks(orioks, outage, expected):
    client, upstream, _, register = orioks
    auth, _ = register()
    body = apply_body(initialise(client, upstream, auth))
    assert client.post(PLAN + '/apply', headers=auth, json=body).status_code == 200
    upstream.failure = '*' if outage else None
    reply = client.delete(ORIOKS + '/connection', headers=auth)
    assert reply.status_code == expected and ('DELETE', '/student/tokens') in upstream.calls
    if outage:
        assert reply.json() == {'upstreamRevoked': False}
    assert client.get(ORIOKS + '/connection', headers=auth).json()['connected'] is False
    assert not client.get(API + '/assignments', headers=auth).json()
    assert not calendar(client, upstream, auth)[0]['lessons']
    assert len(client.get(API + '/tasks', headers=auth).json()) == 1


def test_account_deletion_and_role_permissions(orioks, engine):
    client, upstream, _, register = orioks
    auth, owner = register()
    body = apply_body(initialise(client, upstream, auth))
    assert client.post(PLAN + '/apply', headers=auth, json=body).status_code == 200
    assert client.request('DELETE', API + '/me', headers=auth, json={'password': PLANNER_PASSWORD}).status_code == 204
    with engine.connect() as db:
        for table in ('orioks_connections', 'orioks_pending_connections', 'orioks_operations', 'orioks_planning',
                      'orioks_previews', 'academic_assignments', 'academic_lessons', 'tasks'):
            assert not db.scalar(text(f'SELECT count(*) FROM planner.{table} WHERE user_id=:owner'), {'owner': owner})
        assert not db.scalar(text("SELECT has_table_privilege('planner_analyst', 'planner.orioks_pending_connections', 'SELECT')"))
        assert not db.scalar(text("SELECT has_table_privilege('planner_app', 'planner.orioks_previews', 'DELETE')"))
