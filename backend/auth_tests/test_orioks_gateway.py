import json

import pytest

from app.accounts import AccountError
from app.orioks_gateway import RemoteOrioksClient


def test_backend_gateway_transport():
    client = RemoteOrioksClient('http://localhost:8002', 'test-service-key')

    class Reply:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            pass

        def read(self, size):
            return b'{"data": {"token": "fixture"}}'

    class Opener:
        def open(self, request, timeout):
            assert request.full_url == 'http://localhost:8002/internal/v1/orioks/request'
            assert request.get_header('Authorization') == 'Bearer test-service-key'
            data = json.loads(request.data)
            assert data['path'] == '/auth' and data['login'] == 'student'
            return Reply()

    client.opener = Opener()
    assert client.get('/auth', credentials=('student', 'password')) == {'token': 'fixture'}

    class Offline:
        def open(self, request, timeout):
            raise TimeoutError()

    client.opener = Offline()
    with pytest.raises(AccountError) as exc:
        client.get('/schedule', token='T' * 32)
    assert exc.value.code == 'ORIOKS_UNAVAILABLE'

