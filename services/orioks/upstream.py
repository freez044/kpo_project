"""Fixed-origin HTTPS client for ОРИОКС."""
import base64
import json
import socket
import ssl
import time
from urllib.error import HTTPError, URLError
from urllib.request import Request as URLRequest, build_opener, HTTPSHandler, HTTPRedirectHandler


class UpstreamError(Exception):
    def __init__(self, status, code, message):
        self.status, self.code, self.message = status, code, message


def unavailable():
    return UpstreamError(503, 'ORIOKS_UNAVAILABLE', 'ОРИОКС временно недоступен. Попробуйте обновить данные позже.')


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class OrioksClient:
    def __init__(self):
        self.opener = build_opener(HTTPSHandler(context=ssl.create_default_context()), NoRedirect())

    def get(self, path, *, token=None, credentials=None, deadline=None, method='GET'):
        if deadline is not None and time.monotonic() >= deadline:
            raise unavailable()
        headers = {'Accept': 'application/json', 'User-Agent': 'adaptive_planner/0.4 Windows'}
        if credentials:
            headers['Authorization'] = 'Basic ' + base64.b64encode(f'{credentials[0]}:{credentials[1]}'.encode()).decode()
        elif token:
            headers['Authorization'] = 'Bearer ' + token
        timeout = min(8, max(.1, deadline - time.monotonic())) if deadline else 8
        request = URLRequest('https://orioks.miet.ru/api/v1' + path, headers=headers, method=method)
        try:
            with self.opener.open(request, timeout=timeout) as response:
                raw = response.read(4_000_001)
                if len(raw) > 4_000_000:
                    raise ValueError('response too large')
                return None if method == 'DELETE' and not raw else json.loads(raw)
        except HTTPError as error:
            if error.code == 401:
                raise UpstreamError(400, 'ORIOKS_AUTH_FAILED', 'Неверный логин или пароль ОРИОКС.' if credentials else 'Ключ ОРИОКС отозван. Отключите интеграцию и подключитесь заново.') from None
            if credentials and error.code == 403:
                raise UpstreamError(409, 'ORIOKS_TOKEN_LIMIT', 'ОРИОКС не выдал ключ. Возможно, достигнут лимит восьми подключений. Проверьте активные ключи в ОРИОКС.') from None
            if method == 'DELETE' and error.code == 400:
                return None  # documented already revoked/nonexistent token response
            if error.code == 410:
                raise UpstreamError(502, 'ORIOKS_API_CHANGED', 'Версия API ОРИОКС изменилась. Интеграция требует обновления.') from None
            raise unavailable() from None
        except (URLError, TimeoutError, socket.timeout, OSError):
            raise unavailable() from None
        except (ValueError, UnicodeError):
            raise UpstreamError(502, 'ORIOKS_BAD_RESPONSE', 'ОРИОКС вернул неожиданные данные. Сохранённые данные не изменены.') from None


