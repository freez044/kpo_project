import json

import httpx2
import pytest
from fastapi.testclient import TestClient
from openai import APIConnectionError, APIStatusError, APITimeoutError, RateLimitError
from services.ai.app import create_app


def test_mock_proposal_contract():
    client = TestClient(create_app('test-key', mode='mock'))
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



ENDPOINT = '/internal/v1/schedule-proposals'
HEADERS = {'Authorization': 'Bearer test-key'}
TASK_ID = '10e62993-67e4-44d1-98d1-e1ec086ab82e'


@pytest.fixture
def payload():
    return {
        'schemaVersion': 1,
        'trigger': 'TASK_CREATED',
        'taskId': TASK_ID,
        'idempotencyKey': 'private-key',
        'timezone': 'Europe/Moscow',
        'windowFrom': '2026-12-01T09:00:00Z',
        'windowUntil': '2026-12-01T11:00:00Z',
        'tasks': [dict(id=TASK_ID, title='private-title', status='BACKLOG',
                       priority='HIGH', durationMinutes=30)],
        'busyIntervals': [dict(startAt='2026-12-01T09:00:00Z', endAt='2026-12-01T10:00:00Z')],
        'prompt': 'private-prompt',
    }


@pytest.fixture
def proposal():
    return {
        'schemaVersion': 1,
        'items': [dict(taskId=TASK_ID, startAt='2026-12-01T13:00:00+03:00',
                       endAt='2026-12-01T10:30:00Z', reason='Первый свободный интервал')],
        'unscheduled': [],
    }


class StubLLM:
    def __init__(self, answer):
        self.answer = answer
        self.calls = []

    def generate(self, system_prompt, user_prompt):
        self.calls.append((system_prompt, user_prompt))
        if isinstance(self.answer, Exception):
            raise self.answer
        return self.answer


def test_llm_selected_from_environment(monkeypatch, payload, proposal):
    monkeypatch.setenv('AI_MODE', 'llm')
    fake = StubLLM(json.dumps(proposal))
    with TestClient(create_app('test-key', llm_client=fake)) as client:
        assert client.get('/health').json() == {'status': 'ok', 'mode': 'llm', 'ready': True}
        assert client.post(ENDPOINT, headers={'Authorization': 'Bearer wrong'}, json=payload).status_code == 401
        invalid = dict(payload, unexpected='sensitive')
        assert client.post(ENDPOINT, headers=HEADERS, json=invalid).json() == {
            'detail': 'Invalid proposal request.',
        }
        assert not fake.calls
        response = client.post(ENDPOINT, headers=HEADERS, json=payload)
        assert response.status_code == 200, response.text
        assert response.json() == proposal

    system, user = fake.calls[0]
    assert 'JSON schema:' in system
    assert 'private-' not in user
    assert set(json.loads(user)) == {'tasks', 'timezone', 'windowFrom', 'windowUntil', 'busyIntervals'}


def test_health_with_missing_credentials(monkeypatch, payload):
    monkeypatch.setenv('LLM_API_KEY', '')
    with TestClient(create_app('test-key', mode='llm')) as client:
        assert client.get('/health').json() == {'status': 'ok', 'mode': 'llm', 'ready': False}
        assert client.post(ENDPOINT, headers=HEADERS, json=payload).status_code == 503
    with TestClient(create_app('', mode='mock')) as client:
        assert not client.get('/health').json()['ready']
        assert client.post(ENDPOINT, headers=HEADERS, json=payload).status_code == 503


def test_bad_mode():
    with pytest.raises(ValueError, match='Invalid AI service mode'):
        create_app('test-key', mode='unsupported')


def test_empty_context_skips_provider(payload):
    fake = StubLLM('unexpected')
    payload.update(trigger='USER_REQUEST', taskId=None, tasks=[])
    with TestClient(create_app('test-key', mode='llm', llm_client=fake)) as client:
        assert client.post(ENDPOINT, headers=HEADERS, json=payload).json() == {
            'schemaVersion': 1, 'items': [], 'unscheduled': [],
        }
    assert not fake.calls


@pytest.mark.parametrize('kind', ['malformed', 'schema', 'semantics', 'free-slot'])
def test_rejects_invalid_model_response(kind, payload, proposal):
    if kind == 'malformed':
        answer = 'raw secret'
    else:
        if kind == 'schema':
            del proposal['schemaVersion']
        if kind == 'semantics':
            proposal['items'][0].update(startAt='2026-12-01T09:00:00Z', endAt='2026-12-01T09:30:00Z')
        if kind == 'free-slot':
            proposal.update(items=[], unscheduled=[dict(taskId=TASK_ID, reason='NO_FREE_SLOT')])
        answer = json.dumps(proposal)
    with TestClient(create_app('test-key', mode='llm', llm_client=StubLLM(answer))) as client:
        response = client.post(ENDPOINT, headers=HEADERS, json=payload)
    assert response.status_code == 502
    assert response.json() == {'detail': 'Invalid model response.'}


@pytest.mark.parametrize('case, status', [
    ('timeout', 504), ('gateway-timeout', 504), ('limit', 429), ('connection', 502), ('status', 502),
])
def test_sanitizes_provider_errors(case, status, payload, caplog):
    request = httpx2.Request('POST', 'https://example.invalid')
    raw = 'provider text with sensitive details'
    error = {
        'timeout': APITimeoutError(request),
        'gateway-timeout': APIStatusError(raw, response=httpx2.Response(504, request=request), body=raw),
        'limit': RateLimitError(raw, response=httpx2.Response(429, request=request), body=raw),
        'connection': APIConnectionError(message=raw, request=request),
        'status': APIStatusError(raw, response=httpx2.Response(500, request=request), body=raw),
    }[case]
    with TestClient(create_app('test-key', mode='llm', llm_client=StubLLM(error))) as client:
        response = client.post(ENDPOINT, headers=HEADERS, json=payload)
    assert response.status_code == status
    assert raw not in response.text
    assert raw not in caplog.text


def test_network_denial_is_distinct_from_invalid_credentials(payload, caplog):
    request = httpx2.Request('POST', 'https://example.invalid')
    message = 'Access denied. Please check your network settings.'
    error = APIStatusError(message, response=httpx2.Response(403, request=request), body={'message': message})
    with TestClient(create_app('test-key', mode='llm', llm_client=StubLLM(error))) as client:
        response = client.post(ENDPOINT, headers=HEADERS, json=payload)
    assert response.status_code == 502
    assert response.headers['X-Planner-AI-Failure'] == 'provider_network'
    assert message not in response.text + caplog.text


def test_mock_prioritizes_urgent_task(payload):
    urgent = '20e62993-67e4-44d1-98d1-e1ec086ab82e'
    payload['tasks'].append(dict(id=urgent, title='Urgent', status='BACKLOG',
                                 priority='URGENT', durationMinutes=60))
    with TestClient(create_app('test-key', mode='mock')) as client:
        result = client.post(ENDPOINT, headers=HEADERS, json=payload).json()
    assert [item['taskId'] for item in result['items']] == [urgent]
    assert result['unscheduled'] == [dict(taskId=TASK_ID, reason='NO_FREE_SLOT')]


def test_mock_estimates_only_missing_duration_and_respects_available_hours(payload):
    task = payload['tasks'][0]
    task.update(durationMinutes=None, description='Подготовить презентацию')
    payload['availableIntervals'] = [dict(startAt='2026-12-01T10:15:00Z', endAt='2026-12-01T11:00:00Z')]
    with TestClient(create_app('test-key', mode='mock')) as client:
        result = client.post(ENDPOINT, headers=HEADERS, json=payload).json()
    assert result['durationEstimates'] == [dict(taskId=TASK_ID, durationMinutes=30)]
    assert result['items'][0]['startAt'] == '2026-12-01T10:15:00Z'
    assert result['items'][0]['endAt'] == '2026-12-01T10:45:00Z'


class SequenceLLM(StubLLM):
    def __init__(self, *answers):
        super().__init__(None)
        self.answers = iter(answers)

    def generate(self, system_prompt, user_prompt):
        self.answer = next(self.answers)
        return super().generate(system_prompt, user_prompt)


def upstream_error(status, retry_after=None):
    headers = {} if retry_after is None else {'Retry-After': retry_after}
    request = httpx2.Request('POST', 'https://example.invalid')
    response = httpx2.Response(status, headers=headers, request=request)
    error = RateLimitError if status == 429 else APIStatusError
    return error('secret provider details', response=response, body=None)


def test_recovers_after_temporary_connection_and_bad_json(payload, proposal, monkeypatch):
    delays = []
    monkeypatch.setattr('services.ai.llm_client.sleep', delays.append)
    error = APIConnectionError(request=httpx2.Request('POST', 'https://example.invalid'))
    proposal['items'][0]['reason'] = 'First free slot'
    model = SequenceLLM(error, 'raw secret invalid answer', json.dumps(proposal))
    with TestClient(create_app('test-key', mode='llm', llm_client=model)) as client:
        result = client.post(ENDPOINT, headers=HEADERS, json=payload)
    assert result.status_code == 200, result.text
    assert delays == [0.5]
    assert len(model.calls) == 3
    assert 'Предыдущий ответ' in model.calls[-1][0]
    assert 'raw secret invalid answer' not in str(model.calls[-1])
    assert 'Выбран свободный рабочий интервал' in result.json()['items'][0]['reason']


@pytest.mark.parametrize('status, wait, calls, public_status, failure', [
    (429, '3', 3, 429, 'rate_limit'),
    (429, '180', 1, 429, 'rate_limit'),
    (401, None, 1, 502, 'provider_auth'),
    (403, None, 1, 502, 'provider_auth'),
    (503, None, 3, 502, 'provider_http'),
])
def test_provider_retries_are_bounded(payload, monkeypatch, status, wait, calls, public_status, failure):
    delays = []
    monkeypatch.setattr('services.ai.llm_client.sleep', delays.append)
    model = StubLLM(upstream_error(status, wait))
    with TestClient(create_app('test-key', mode='llm', llm_client=model)) as client:
        result = client.post(ENDPOINT, headers=HEADERS, json=payload)
    assert result.status_code == public_status
    assert result.headers['X-Planner-AI-Failure'] == failure
    assert len(model.calls) == calls
    assert len(delays) == calls - 1
    if wait and calls > 1:
        assert all(delay >= int(wait) for delay in delays)
    assert 'secret provider details' not in result.text


def test_llm_receives_only_estimation_context(payload, proposal):
    payload['tasks'][0].update(durationMinutes=None, title='Подготовить отчёт', description='Сверить таблицу')
    proposal['durationEstimates'] = [dict(taskId=TASK_ID, durationMinutes=30)]
    model = StubLLM(json.dumps(proposal))
    with TestClient(create_app('test-key', mode='llm', llm_client=model)) as client:
        result = client.post(ENDPOINT, headers=HEADERS, json=payload)
    assert result.status_code == 200, result.text
    system, user = model.calls[0]
    assert 'по-русски' in system
    assert json.loads(user)['tasks'][0]['description'] == 'Сверить таблицу'
    assert result.json()['durationEstimates'] == proposal['durationEstimates']
