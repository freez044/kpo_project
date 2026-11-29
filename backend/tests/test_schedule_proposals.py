from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.accounts import AuthSettings
from app.ai_client import unavailable
from app.main import create_app

API = '/api/v1'
PROPOSALS = API + '/ai/proposals'
GENERATE = API + '/ai/schedule-proposals'


class FakeAI:
    configured = True

    def __init__(self):
        self.calls = []
        self.response = None
        self.failure = None

    def generate(self, context, request_id):
        assert request_id
        self.calls.append(context)
        if self.failure:
            raise self.failure
        if self.response is not None:
            return self.response

        items, unscheduled = [], []
        start = datetime.fromisoformat(context['windowFrom'])
        end = datetime.fromisoformat(context['windowUntil'])
        busy = [(datetime.fromisoformat(row['startAt']), datetime.fromisoformat(row['endAt']))
                for row in context['busyIntervals']]
        for task in context['tasks']:
            record = {'taskId': task['id']}
            if task['status'] in {'DONE', 'CANCELLED', 'IN_HOLD'}:
                unscheduled.append(dict(record, reason='INACTIVE'))
                continue
            if task['durationMinutes'] is None:
                unscheduled.append(dict(record, reason='DURATION_REQUIRED'))
                continue
            duration = timedelta(minutes=task['durationMinutes'])
            latest = min(end, datetime.fromisoformat(task['deadline'])) if task['deadline'] else end
            slot = start
            for busy_start, busy_end in sorted(busy):
                if slot + duration <= busy_start:
                    break
                slot = max(slot, busy_end)
            if slot + duration <= latest:
                items.append(dict(record, startAt=slot.isoformat(), endAt=(slot + duration).isoformat(),
                                  reason='Available'))
                busy.append((slot, slot + duration))
            else:
                unscheduled.append(dict(record, reason='NO_FREE_SLOT'))
        return {'schemaVersion': 1, 'items': items, 'unscheduled': unscheduled}


@pytest.fixture
def planner(engine, tmp_path):
    ai = FakeAI()
    created = []
    with TestClient(create_app(AuthSettings(db_path=tmp_path / 'local.sqlite'), postgres_engine=engine,
                               ai_client=ai)) as client:
        def register():
            email = f'schedule-{uuid4().hex}@example.org'
            response = client.post(API + '/auth/register', json=dict(
                email=email, password='test-passphrase', firstName='Schedule', lastName='Test',
                timezone='Europe/Moscow',
            ))
            assert response.status_code == 201, response.text
            body = response.json()
            created.append(body['user']['id'])
            return {'Authorization': 'Bearer ' + body['accessToken']}, body['user']['id']

        yield client, ai, register
    with engine.begin() as connection:
        connection.execute(text('DELETE FROM planner.users WHERE id=ANY(CAST(:ids AS uuid[]))'),
                           {'ids': created})


@pytest.fixture
def window():
    start = (datetime.now(UTC) + timedelta(days=2)).replace(minute=0, second=0, microsecond=0)
    return start, start + timedelta(hours=6)


def create(client, route, headers, **values):
    response = client.post(API + route, headers=headers, json=values)
    assert response.status_code == 201, response.text
    return response.json()


def generate(client, headers, window, *, key=None, **scope):
    if key:
        headers = headers | {'Idempotency-Key': key}
    return client.post(GENERATE, headers=headers, json=dict(
        windowFrom=window[0].isoformat(), windowUntil=window[1].isoformat(), **scope,
    ))


def intervals(client, headers, window):
    response = client.get(API + '/calendar', headers=headers, params={
        'from': window[0].isoformat(), 'to': window[1].isoformat(),
    })
    assert response.status_code == 200, response.text
    return response.json()['scheduleItems']


def test_schedule_is_account_scoped_and_concurrent_confirmation_is_idempotent(planner, window):
    client, ai, register = planner
    headers, _ = register()
    other, _ = register()
    start, end = window
    goal_deadline = start + timedelta(hours=4)
    goal = create(client, '/goals', headers, title='Sensitive goal', deadline=goal_deadline.isoformat())
    task = create(client, '/tasks', headers, title='Sensitive title', description='Sensitive notes',
                  durationMinutes=60, goalId=goal['id'], priority='URGENT', deadline=end.isoformat())
    other_task = create(client, '/tasks', other, title='Another account', durationMinutes=60)
    event_end = start + timedelta(hours=1)
    create(client, '/calendar-events', headers, title='Sensitive event',
           startAt=start.isoformat(), endAt=event_end.isoformat())
    assert intervals(client, headers, window) == []
    assert client.post(GENERATE, json={}).status_code == 401
    assert generate(client, headers, window, taskId=other_task['id']).status_code == 404

    response = generate(client, headers, window, key='first', goalId=goal['id'])
    assert response.status_code == 201, response.text
    draft = response.json()
    assert draft['status'] == 'PENDING' and draft['trigger'] == 'USER_REQUEST'
    assert datetime.fromisoformat(draft['result']['items'][0]['startAt']) == event_end
    context = ai.calls[-1]
    assert 'Sensitive' not in str(context)
    assert context['timezone'] == 'Europe/Moscow'
    assert context['tasks'] == [
        dict(id=task['id'], status='BACKLOG', title='Задача 1', priority='URGENT',
             durationMinutes=60, deadline=goal_deadline.isoformat()),
    ]
    assert context['busyIntervals'] == [dict(startAt=start.isoformat(), endAt=event_end.isoformat())]
    calls = len(ai.calls)
    assert generate(client, headers, window, key='first', goalId=goal['id']).json() == draft
    assert len(ai.calls) == calls
    assert generate(client, headers, window, key='first', taskId=task['id']).status_code == 409
    route = PROPOSALS + '/' + draft['id']
    assert client.get(route, headers=other).status_code == 404
    assert client.post(route + '/apply', headers=other).status_code == 404
    assert client.post(route + '/reject', headers=other).status_code == 404
    assert all(result['id'] != draft['id'] for result in client.get(PROPOSALS, headers=other).json())
    assert intervals(client, headers, window) == []

    with ThreadPoolExecutor(max_workers=2) as executor:
        confirmations = list(executor.map(lambda _: client.post(route + '/apply', headers=headers), range(2)))
    assert all(result.status_code == 200 for result in confirmations), [r.text for r in confirmations]
    saved = confirmations[0].json()
    assert confirmations[1].json() == saved
    assert saved['status'] == 'ACCEPTED'
    assert len(intervals(client, headers, window)) == 1
    assert saved['appliedItems'][0]['taskId'] == task['id']
    assert client.delete(API + '/tasks/' + task['id'], headers=headers).status_code == 204
    assert intervals(client, headers, window) == []


def test_apply_detects_calendar_conflict_and_stale_task_without_partial_writes(planner, window):
    client, _, register = planner
    headers, _ = register()
    create(client, '/tasks', headers, title='First', priority='HIGH', durationMinutes=30)
    second = create(client, '/tasks', headers, title='Second', durationMinutes=30)
    response = generate(client, headers, window)
    assert response.status_code == 201, response.text
    draft = response.json()
    route = PROPOSALS + '/' + draft['id']
    slot = draft['result']['items'][1]
    assert slot['taskId'] == second['id']
    event = create(client, '/calendar-events', headers, title='New conflict',
                   startAt=slot['startAt'], endAt=slot['endAt'])
    conflict = client.post(route + '/apply', headers=headers)
    assert conflict.status_code == 409 and conflict.json()['error']['code'] == 'AI_PROPOSAL_STALE'
    assert intervals(client, headers, window) == []
    assert client.delete(API + '/calendar-events/' + event['id'], headers=headers).status_code == 204
    assert client.patch(API + '/tasks/' + second['id'], headers=headers, json={'priority': 'URGENT'}).status_code == 200
    assert client.post(route + '/apply', headers=headers).status_code == 409
    assert intervals(client, headers, window) == []
    assert client.get(route, headers=headers).json()['status'] == 'PENDING'
    assert client.post(route + '/reject', headers=headers).json()['status'] == 'REJECTED'
    assert client.post(route + '/reject', headers=headers).json()['status'] == 'REJECTED'
    assert client.post(route + '/apply', headers=headers).status_code == 409


def test_apply_edits_and_private_history(planner, window):
    client, _, register = planner
    headers, _ = register()
    task = create(client, '/tasks', headers, title='Task', durationMinutes=30)
    response = generate(client, headers, window, taskId=task['id'])
    assert response.status_code == 201, response.text
    route = PROPOSALS + '/' + response.json()['id']
    start = window[0] + timedelta(hours=2)
    end = start + timedelta(minutes=30)
    slot = dict(taskId=task['id'], startAt=start.isoformat(), endAt=end.isoformat())
    wrong = dict(slot, taskId=str(uuid4()))
    assert client.post(route + '/apply', headers=headers, json={'finalData': {'items': [wrong]}}).status_code == 422

    edit = {'finalData': {'items': [slot]}}
    response = client.post(route + '/apply', headers=headers, json=edit)
    assert response.status_code == 200, response.text
    assert response.json()['status'] == 'EDITED'
    assert client.post(route + '/apply', headers=headers, json=edit).json() == response.json()
    assert client.post(route + '/apply', headers=headers).status_code == 409
    assert client.post(route + '/reject', headers=headers).status_code == 409

    assert client.patch(API + '/me', headers=headers, json={'aiHistoryEnabled': False}).status_code == 200
    private_task = create(client, '/tasks', headers, title='Private', durationMinutes=30)
    private = generate(client, headers, window, taskId=private_task['id'])
    assert private.status_code == 201, private.text
    private_route = PROPOSALS + '/' + private.json()['id']
    assert client.post(private_route + '/apply', headers=headers).json()['status'] == 'ACCEPTED'
    assert client.get(private_route, headers=headers).status_code == 404
    assert client.post(private_route + '/apply', headers=headers).status_code == 404
    assert len(intervals(client, headers, window)) == 2


def test_failures_keep_created_objects_and_invalid_responses_are_not_stored(planner, window):
    client, ai, register = planner
    headers, _ = register()
    ai.failure = unavailable()
    goal = create(client, '/goals', headers, title='Goal')
    task = create(client, '/tasks', headers, title='Task', durationMinutes=30, goalId=goal['id'])
    assert [call['trigger'] for call in ai.calls] == ['GOAL_CREATED', 'TASK_CREATED']
    assert client.get(API + '/tasks/' + task['id'], headers=headers).status_code == 200
    assert client.get(API + '/goals/' + goal['id'], headers=headers).status_code == 200
    assert generate(client, headers, window).status_code == 503
    ai.failure = None
    ai.response = {'schemaVersion': 1, 'items': [],
                   'unscheduled': [dict(taskId=str(uuid4()), reason='NO_FREE_SLOT')]}
    assert generate(client, headers, window).status_code == 502
    assert client.get(PROPOSALS, headers=headers).json() == []
    assert intervals(client, headers, window) == []


def test_background_creation_also_works_for_desktop_sync(planner):
    client, ai, register = planner
    headers, account = register()
    task_id, goal_id = str(uuid4()), str(uuid4())
    snapshot = client.get(API + '/sync', headers=headers)
    response = client.post(API + '/sync', headers=headers | {'If-Match': snapshot.headers['ETag']}, json={
        'accountId': account,
        'changes': [
            dict(entity='goals', id=goal_id, operation='create', data={'title': 'Goal'}),
            dict(entity='tasks', id=task_id, operation='create',
                 data={'title': 'Task', 'goalId': goal_id, 'durationMinutes': 30}),
        ],
    })
    assert response.status_code == 200, response.text
    assert [call['trigger'] for call in ai.calls] == ['GOAL_CREATED', 'TASK_CREATED']
    drafts = client.get(PROPOSALS, headers=headers).json()
    assert {draft['trigger'] for draft in drafts} == {'GOAL_CREATED', 'TASK_CREATED'}
    assert all(draft['status'] == 'PENDING' for draft in drafts)
    assert {draft['result']['items'][0]['taskId'] for draft in drafts} == {task_id}


def test_reschedule_after_rejection_with_categorized_task_and_event(planner, window):
    client, _, register = planner
    headers, _ = register()
    category = create(client, '/categories', headers, name='Учебная')
    goal = create(client, '/goals', headers, title='Цель')
    task = create(client, '/tasks', headers, title='Задача с длительностью', categoryId=category['id'],
                  durationMinutes=30, goalId=goal['id'])
    assert task['categoryId'] == category['id']
    assert task['durationMinutes'] == 30
    drafts = client.get(PROPOSALS, headers=headers).json()
    assert any(draft['trigger'] == 'TASK_CREATED' and draft['taskId'] == task['id'] for draft in drafts)
    assert any(draft['trigger'] == 'GOAL_CREATED' and draft['goalId'] == goal['id'] for draft in drafts)
    assert intervals(client, headers, window) == []

    updated = client.patch(API + '/tasks/' + task['id'], headers=headers, json={'durationMinutes': 45})
    assert updated.status_code == 200, updated.text
    assert updated.json()['categoryId'] == category['id']
    start, _ = window
    event_end = start + timedelta(minutes=30)
    create(client, '/calendar-events', headers, title='Занято', startAt=start.isoformat(), endAt=event_end.isoformat())

    rejected = generate(client, headers, window, key='reject', taskId=task['id'])
    assert rejected.status_code == 201, rejected.text
    proposal_id = rejected.json()['id']
    assert client.post(f'{PROPOSALS}/{proposal_id}/reject', headers=headers).json()['status'] == 'REJECTED'
    assert intervals(client, headers, window) == []

    response = generate(client, headers, window, key='apply', taskId=task['id'])
    assert response.status_code == 201, response.text
    path = f"{PROPOSALS}/{response.json()['id']}/apply"
    applied = client.post(path, headers=headers)
    assert applied.status_code == 200, applied.text
    assert client.post(path, headers=headers).json() == applied.json()
    items = intervals(client, headers, window)
    assert len(items) == 1
    assert items[0]['taskId'] == task['id']
    assert datetime.fromisoformat(items[0]['startAt']) == event_end
    assert datetime.fromisoformat(items[0]['endAt']) == event_end + timedelta(minutes=45)
