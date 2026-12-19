"""HTTP client for the internal AI service."""
import json
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from app.accounts import AccountError
from app.orioks_gateway import NoRedirect

MAX_RESPONSE_BYTES = 128 * 1024


def unavailable():
    return AccountError(503, 'AI_UNAVAILABLE', 'Сервис ИИ недоступен. Проверьте, запущен ли он, или повторите позже.')


def invalid_response():
    return AccountError(502, 'AI_BAD_RESPONSE', 'Модель вернула некорректный ответ. Повторите запрос или сократите период планирования.')


def timed_out():
    return AccountError(504, 'AI_TIMEOUT', 'ИИ не ответил вовремя. Повторите запрос или сократите период планирования.')


class AIClient:
    def __init__(self, url: str | None, token: str):
        self.url = None
        self.assistant_url = None
        self.token = token
        if url:
            parsed = urlsplit(url)
            if (parsed.scheme not in {'http', 'https'} or not parsed.hostname
                    or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.port == 0):
                raise ValueError('Invalid AI_SERVICE_URL')
            self.url = url.rstrip('/') + '/internal/v1/schedule-proposals'
            self.assistant_url = url.rstrip('/') + '/internal/v1/assistant'
        self.opener = build_opener(ProxyHandler({}), NoRedirect())

    @property
    def configured(self):
        return bool(self.url and self.token)

    def generate(self, context: dict, request_id: str):
        return self._send(self.url, context, request_id)

    def assistant(self, context: dict, request_id: str):
        return self._send(self.assistant_url, context, request_id)

    def _send(self, url, context, request_id):
        if not self.configured:
            raise unavailable()
        request = Request(url, method='POST', data=json.dumps(context).encode(), headers={
            'Authorization': 'Bearer ' + self.token,
            'Content-Type': 'application/json',
            'X-Request-ID': request_id,
        })
        try:
            with self.opener.open(request, timeout=context.get('timeBudgetSeconds', 45) + 3) as reply:
                body = reply.read(MAX_RESPONSE_BYTES + 1)
                if len(body) > MAX_RESPONSE_BYTES:
                    raise invalid_response()
                return json.loads(body)
        except HTTPError as exc:
            status = exc.code
            failure = exc.headers.get('X-Planner-AI-Failure') if exc.headers else None
            exc.close()
            if status == 429:
                raise AccountError(429, 'AI_RATE_LIMIT', 'Достигнут лимит запросов к провайдеру ИИ. Повторите позже.') from None
            if status == 504:
                raise timed_out() from None
            if failure == 'provider_network':
                raise AccountError(502, 'AI_PROVIDER_NETWORK',
                                   'Провайдер ИИ отклонил запрос из текущей сети. Проверьте подключение сервера и повторите запрос.') from None
            if failure == 'provider_auth':
                raise AccountError(502, 'AI_PROVIDER_AUTH', 'Провайдер ИИ отклонил авторизацию. Обратитесь к администратору.') from None
            if failure in {'provider_http', 'provider_connection'}:
                raise AccountError(502, 'AI_PROVIDER_UNAVAILABLE', 'Внешний провайдер ИИ недоступен. Повторите позже.') from None
            if status in {400, 401, 403, 404, 503}:
                raise unavailable() from None
            raise invalid_response() from None
        except (URLError, OSError) as exc:
            if isinstance(getattr(exc, 'reason', exc), TimeoutError):
                raise timed_out() from None
            raise unavailable() from None
        except ValueError:
            raise invalid_response() from None
