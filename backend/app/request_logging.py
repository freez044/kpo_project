"""Request diagnostics without logging request bodies, queries or credentials."""
import logging
import os
import traceback
from pathlib import Path
from time import perf_counter
from uuid import uuid4

from fastapi.responses import JSONResponse

logger = logging.getLogger('planner.http')


def configure_logging():
    if not logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter('%(asctime)s %(levelname)s %(name)s %(message)s'))
        logger.addHandler(handler)
        logger.propagate = False
    logger.setLevel(os.getenv('PLANNER_LOG_LEVEL', 'INFO').upper())


async def log_request(request, call_next):
    request_id = uuid4().hex
    request.state.request_id = request_id
    start = perf_counter()
    try:
        response = await call_next(request)
    except Exception as exc:
        frames = ' > '.join(
            f'{Path(frame.filename).name}:{frame.lineno}:{frame.name}'
            for frame in traceback.extract_tb(exc.__traceback__)[-8:]
        )
        logger.error('request_id=%s exception=%s stack=%s', request_id, type(exc).__name__, frames)
        response = JSONResponse({'error': {
            'code': 'INTERNAL_ERROR', 'message': 'Внутренняя ошибка сервера.',
            'requestId': request_id,
        }}, status_code=500)
    response.headers['X-Request-ID'] = request_id
    response.headers.setdefault('Cache-Control', 'no-store')
    response.headers.setdefault('X-Content-Type-Options', 'nosniff')
    route = getattr(request.scope.get('route'), 'path', '<unmatched>')
    level = logging.ERROR if response.status_code >= 500 else logging.INFO
    logger.log(level, 'request_id=%s method=%s route=%s status=%s duration_ms=%.1f',
               request_id, request.method, route, response.status_code, 1000 * (perf_counter() - start))
    return response

