"""Entrypoint for the single-instance Render demo."""
import hashlib
import json
import os
from pathlib import Path
import secrets
import signal
import subprocess
import sys
import time
from urllib.parse import urlsplit

from alembic import command
from alembic.config import Config
from psycopg import sql
from sqlalchemy import create_engine, make_url


def migrate():
    url = make_url(os.environ['DATABASE_URL'])
    if url.drivername not in {'postgres', 'postgresql', 'postgresql+psycopg'}:
        raise ValueError('A dedicated PostgreSQL database is required')
    url = url.set(drivername='postgresql+psycopg')
    password = os.environ['PLANNER_DB_PASSWORD']
    if len(password) < 32:
        raise ValueError('Invalid database secret')
    engine = create_engine(url, hide_parameters=True, connect_args={'connect_timeout': 10})
    try:
        with engine.begin() as conn:
            conn.exec_driver_sql("SELECT pg_advisory_xact_lock(hashtext('studyplan-migrations'))")
            config = Config('alembic.ini')
            config.attributes['connection'] = conn
            command.upgrade(config, 'head')

            # Keep the migration owner's credentials out of the web processes.
            pg = conn.connection.driver_connection
            if not pg.execute("SELECT 1 FROM pg_roles WHERE rolname='planner_backend'").fetchone():
                pg.execute('CREATE ROLE planner_backend LOGIN IN ROLE planner_app')
            encrypted = pg.pgconn.encrypt_password(
                password.encode(), b'planner_backend', b'scram-sha-256').decode()
            pg.execute(sql.SQL('ALTER ROLE planner_backend PASSWORD {}').format(sql.Literal(encrypted)))
    finally:
        engine.dispose()
    print('Database migrations complete.')
    return url.set(username='planner_backend', password=password).render_as_string(hide_password=False)


def configure_proxy():
    port = int(os.getenv('PORT', '10000'))
    if port in {8000, 8001, 8002} or not 1024 <= port <= 65535:
        raise ValueError('Invalid public port')
    template = Path('/app/nginx.template').read_text()
    config = (template.replace('listen 8080;', f'listen {port};')
              .replace('worker_processes auto;', 'worker_processes 1;')
              .replace('__API_BACKEND__', 'http://127.0.0.1:8000')
              .replace('__NGINX_RESOLVER__', '127.0.0.1')
              .replace('access_log /dev/stdout;', 'access_log off;'))
    Path('/tmp/nginx.conf').write_text(config)


def main():
    os.umask(0o077)
    origin = os.environ['RENDER_EXTERNAL_URL'].rstrip('/')
    parsed = urlsplit(origin)
    if parsed.scheme != 'https' or not parsed.hostname or parsed.path or parsed.query or parsed.fragment:
        raise ValueError('Invalid Render HTTPS origin')
    signing = os.environ['JWT_SIGNING_SECRET']
    encryption = os.environ['ORIOKS_ENCRYPTION_SECRET']
    if min(len(signing), len(encryption)) < 32 or signing == encryption:
        raise ValueError('Two independent Render secrets are required')
    Path('/data/jwt.key').write_text(signing)
    Path('/data/orioks.key').write_bytes(hashlib.sha256(encryption.encode()).digest())
    configure_proxy()
    ai_token, gateway_token = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
    backend = {
        'DATABASE_URL': migrate(),
        'AUTH_ALLOWED_ORIGINS': json.dumps([origin]),
        'AUTH_COOKIE_SECURE': 'true',
        'AUTH_SECRET_PATH': '/data/jwt.key',
        'AUTH_ORIOKS_KEY_PATH': '/data/orioks.key',
        'AUTH_ATTACHMENT_PATH': '/data/attachments',
        'AUTH_ATTACHMENTS_IN_DB': 'true',
        'AI_SERVICE_URL': 'http://127.0.0.1:8001',
        'AI_SERVICE_TOKEN': ai_token,
        'AUTH_ORIOKS_SERVICE_URL': 'http://127.0.0.1:8002',
        'AUTH_ORIOKS_SERVICE_TOKEN': gateway_token,
    }
    ai = {key: os.environ[key] for key in ('LLM_BASE_URL', 'LLM_MODEL', 'LLM_API_KEY') if key in os.environ}
    ai.update(AI_MODE=os.getenv('AI_MODE', 'mock'), AI_SERVICE_TOKEN=ai_token)
    if ai['AI_MODE'] == 'llm' and not all(ai.get(k) for k in ('LLM_BASE_URL', 'LLM_MODEL', 'LLM_API_KEY')):
        raise ValueError('Set LLM_BASE_URL, LLM_MODEL and LLM_API_KEY for AI_MODE=llm')

    children = []
    base = {'PATH': os.environ['PATH'], 'PYTHONPATH': '/app', 'PYTHONDONTWRITEBYTECODE': '1',
            'PYTHONUNBUFFERED': '1', 'WEB_CONCURRENCY': '1'}

    def serve(module, port, settings):
        args = [sys.executable, '-m', 'uvicorn', module, '--host', '127.0.0.1', '--port', str(port),
                '--no-access-log']
        children.append(subprocess.Popen(args, env=base | settings))

    def stop(*_):
        raise SystemExit(0)

    signal.signal(signal.SIGTERM, stop)
    try:
        serve('services.ai.app:app', 8001, ai)
        serve('services.orioks.app:app', 8002, {'ORIOKS_SERVICE_TOKEN': gateway_token})
        serve('app.main:app', 8000, backend)
        children.append(subprocess.Popen(
            ['nginx', '-e', 'stderr', '-c', '/tmp/nginx.conf', '-g', 'daemon off;'], env=base))
        while all(child.poll() is None for child in children):
            time.sleep(1)
        raise SystemExit('A StudyPlan service stopped unexpectedly')
    finally:
        for child in children:
            if child.poll() is None:
                child.terminate()
        for child in children:
            try:
                child.wait(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                child.wait()


if __name__ == '__main__':
    main()
