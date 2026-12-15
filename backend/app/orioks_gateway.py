"""Internal HTTP transport from Planner API to the ОРИОКС gateway."""
import json
import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from app.accounts import AccountError


def unavailable():
    return AccountError(503, 'ORIOKS_UNAVAILABLE', 'Сервис ОРИОКС недоступен. Повторите попытку позже.')


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class RemoteOrioksClient:
    def __init__(self, url, key):
        self.url = url.rstrip('/') + '/internal/v1/orioks/request' if url else ''
        self.key = key
        if url:
            parsed = urlsplit(url)
            if (parsed.scheme not in {'http', 'https'} or not parsed.hostname
                    or parsed.username or parsed.password or parsed.query or parsed.fragment):
                raise ValueError('Invalid ORIOKS_SERVICE_URL')
        self.opener = build_opener(ProxyHandler({}), NoRedirect())

    def get(self, path, *, token=None, credentials=None, deadline=None, method='GET'):
        if not self.url or not self.key:
            raise unavailable()
        remaining = deadline - time.monotonic() if deadline is not None else 9
        if remaining <= 0:
            raise unavailable()
        payload = {'path': '/student/tokens' if method == 'DELETE' else path,
                   'method': method, 'timeoutSeconds': min(8, remaining)}
        if token:
            payload['token'] = token
        if credentials:
            payload['login'], payload['password'] = credentials
        request = Request(self.url, data=json.dumps(payload).encode(), method='POST', headers={
            'Authorization': 'Bearer ' + self.key, 'Content-Type': 'application/json',
        })
        try:
            with self.opener.open(request, timeout=min(9, remaining)) as reply:
                body = reply.read(25_000_001)
                if len(body) > 25_000_000:
                    raise unavailable()
                return json.loads(body)['data']
        except HTTPError as exc:
            try:
                error = json.loads(exc.read(8192))['error']
                if error['code'] in {'ORIOKS_AUTH_FAILED', 'ORIOKS_TOKEN_LIMIT', 'ORIOKS_API_CHANGED',
                                     'ORIOKS_BAD_RESPONSE', 'ORIOKS_UNAVAILABLE'}:
                    raise AccountError(exc.code, error['code'], error['message']) from None
            except (ValueError, TypeError, KeyError):
                pass
            raise unavailable() from None
        except (URLError, OSError, ValueError, TypeError, KeyError):
            raise unavailable() from None

