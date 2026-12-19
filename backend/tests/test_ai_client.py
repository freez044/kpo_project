from io import BytesIO
from urllib.error import HTTPError, URLError

import pytest

from app.accounts import AccountError
from app.ai_client import AIClient


@pytest.mark.parametrize('status, failure, public_status, code', [
    (502, 'provider_connection', 502, 'AI_PROVIDER_UNAVAILABLE'),
    (502, 'provider_auth', 502, 'AI_PROVIDER_AUTH'),
    (502, 'provider_network', 502, 'AI_PROVIDER_NETWORK'),
    (502, 'invalid_proposal', 502, 'AI_BAD_RESPONSE'),
    (503, None, 503, 'AI_UNAVAILABLE'),
    (504, 'timeout', 504, 'AI_TIMEOUT'),
    (429, 'rate_limit', 429, 'AI_RATE_LIMIT'),
    (None, None, 503, 'AI_UNAVAILABLE'),
])
def test_internal_failure_maps_to_a_sanitized_planner_error(monkeypatch, status, failure, public_status, code):
    client = AIClient('http://service.invalid', 'synthetic-service-token')

    def respond(request, *, timeout):
        assert timeout == 48
        if status is None:
            raise URLError('sensitive internal address')
        headers = {} if failure is None else {'X-Planner-AI-Failure': failure}
        raise HTTPError(request.full_url, status, 'sensitive reason', headers, BytesIO(b'sensitive response'))

    monkeypatch.setattr(client.opener, 'open', respond)
    with pytest.raises(AccountError) as raised:
        client.generate({}, 'test-request')
    assert (raised.value.status, raised.value.code) == (public_status, code)
    assert 'sensitive' not in str(raised.value)
