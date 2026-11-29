from fastapi.testclient import TestClient
from services.ai.app import create_app


def test_mock_proposal_contract():
    client = TestClient(create_app('test-key'))
    endpoint = '/internal/v1/schedule-proposals'
    headers = {'Authorization': 'Bearer test-key'}
    task = '10e62993-67e4-44d1-98d1-e1ec086ab82e'
    payload = dict(schemaVersion=1, trigger='TASK_CREATED', idempotencyKey='test-1',
                   timezone='Europe/Moscow', taskId=task,
                   windowFrom='2026-11-28T09:00:00Z', windowUntil='2026-11-28T12:00:00Z',
                   tasks=[dict(id=task, title='План', status='BACKLOG', priority='HIGH', durationMinutes=30)],
                   busyIntervals=[dict(startAt='2026-11-28T09:00:00Z', endAt='2026-11-28T10:00:00Z')])
    assert client.get('/health').json()['ready']
    assert client.post(endpoint, json=payload).status_code == 401
    answer = client.post(endpoint, headers=headers, json=payload)
    assert answer.status_code == 200, answer.text
    assert answer.json()['items'][0]['startAt'] == '2026-11-28T10:00:00Z'
    assert answer.json() == client.post(endpoint, headers=headers, json=payload).json()
    payload['tasks'][0]['deadline'] = '2026-11-28T10:10:00Z'
    assert client.post(endpoint, headers=headers, json=payload).json()['unscheduled'][0]['reason'] == 'NO_FREE_SLOT'
    payload['timezone'] = 'unknown'
    assert client.post(endpoint, headers=headers, json=payload).status_code == 422

