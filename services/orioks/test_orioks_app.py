from fastapi.testclient import TestClient
from services.orioks.app import create_app


def test_gateway_contract():
    class Upstream:
        def __init__(self):
            self.paths = []

        def get(self, path, *, token, credentials, deadline, method):
            self.paths.append((path, method))
            return None if method == 'DELETE' else {'title': 'demo'}

    upstream = Upstream()
    client = TestClient(create_app('test-key', upstream))
    path = '/internal/v1/orioks/request'
    headers = {'Authorization': 'Bearer test-key'}
    token = 'T' * 32
    assert client.get('/health').json()['ready']
    assert client.post(path, json={'path': '/schedule', 'token': token}).status_code == 401
    assert client.post(path, headers=headers, json={'path': '/schedule/../../auth', 'token': token}).status_code == 422
    assert client.post(path, headers=headers, json={
        'path': '/schedule/groups/123', 'token': token,
    }).json() == {'data': {'title': 'demo'}}
    assert client.post(path, headers=headers, json={
        'path': '/student/tokens', 'method': 'DELETE', 'token': token,
    }).json() == {'data': None}
    assert upstream.paths == [('/schedule/groups/123', 'GET'), ('/student/tokens/' + token, 'DELETE')]

