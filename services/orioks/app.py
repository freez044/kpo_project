"""Private gateway for the supported ОРИОКС operations."""
from hmac import compare_digest
import logging
import os
import re
from time import monotonic
from typing import Annotated, Literal

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, SecretStr

from .upstream import OrioksClient, UpstreamError

log = logging.getLogger('uvicorn.error')
GET_PATH = re.compile(r'/student(?:/disciplines(?:/[0-9]{1,12}/events)?)?|/schedule(?:/timetable|/groups(?:/[0-9]{1,12})?)?')
TOKEN = re.compile(r'[A-Za-z0-9]{32}')


class GatewayRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    path: str = Field(max_length=100)
    method: Literal['GET', 'DELETE'] = 'GET'
    token: SecretStr | None = None
    login: SecretStr | None = None
    password: SecretStr | None = None
    timeoutSeconds: float = Field(default=8, gt=0, le=8, allow_inf_nan=False)


def create_app(token=None, upstream=None):
    app = FastAPI(title='Planner ОРИОКС Gateway', version='1.0.0')
    secret = token if token is not None else os.getenv('ORIOKS_SERVICE_TOKEN', '')
    client = upstream if upstream is not None else OrioksClient()

    def authenticate(authorization: Annotated[str | None, Header()] = None):
        if not secret:
            raise HTTPException(503, 'Service authentication is not configured.')
        if not compare_digest((authorization or '').encode(), ('Bearer ' + secret).encode()):
            raise HTTPException(401, 'Invalid service credentials.')

    @app.exception_handler(RequestValidationError)
    async def validation_error(request, exc):
        return JSONResponse({'detail': 'Invalid gateway request.'}, status_code=422)

    @app.exception_handler(UpstreamError)
    async def upstream_error(request, exc):
        log.warning('orioks_upstream status=%s code=%s', exc.status, exc.code)
        return JSONResponse({'error': {'code': exc.code, 'message': exc.message}}, status_code=exc.status)

    @app.get('/health')
    def health():
        return {'status': 'ok', 'ready': bool(secret)}

    @app.post('/internal/v1/orioks/request', dependencies=[Depends(authenticate)])
    def forward(data: GatewayRequest):
        token = data.token.get_secret_value() if data.token else ''
        credentials = None
        if data.path == '/auth' and data.method == 'GET':
            if data.login is None or data.password is None or data.token is not None:
                raise HTTPException(422, 'Invalid gateway credentials.')
            login, password = data.login.get_secret_value(), data.password.get_secret_value()
            if not (0 < len(login) <= 200 and 0 < len(password) <= 1024) or ':' in login or any(ord(c) < 32 for c in login):
                raise HTTPException(422, 'Invalid gateway credentials.')
            credentials = (login, password)
        else:
            if not TOKEN.fullmatch(token) or data.login is not None or data.password is not None:
                raise HTTPException(422, 'Invalid gateway credentials.')
            if data.method == 'DELETE':
                if data.path != '/student/tokens':
                    raise HTTPException(422, 'Unsupported ОРИОКС operation.')
            elif not GET_PATH.fullmatch(data.path):
                raise HTTPException(422, 'Unsupported ОРИОКС operation.')
        path = f'{data.path}/{token}' if data.method == 'DELETE' else data.path
        return {'data': client.get(path, token=token or None, credentials=credentials,
                                   deadline=monotonic() + data.timeoutSeconds, method=data.method)}

    return app


app = create_app()

