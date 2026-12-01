"""Read-only ОРИОКС integration, fixed HTTPS origin, encrypted per-user token."""
from contextlib import contextmanager
from datetime import datetime, timezone
import json
import os
import re
import secrets
import time
from tempfile import NamedTemporaryFile
from typing import Annotated

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, SecretStr, ValidationError, field_validator
from app.accounts import AccountService, AccountError, PublicUser, unauthorized
from app.orioks_gateway import RemoteOrioksClient, unavailable


class ConnectInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    login: str = Field(min_length=1, max_length=200)
    password: SecretStr = Field(min_length=1, max_length=1024)

    @field_validator('login')
    @classmethod
    def login_valid(cls, value):
        value = value.strip()
        if not value or ':' in value or any(ord(c) < 32 for c in value):
            raise ValueError('Некорректный логин')
        return value


class Student(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)
    full_name: str = Field(max_length=500)
    group: str = Field(min_length=1, max_length=100)
    course: int | None = None
    semester: int | None = None
    year: str | None = None


class Event(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    alias: str | None = Field(default=None, max_length=500)
    name: str | None = Field(default=None, max_length=1000)
    type: str = Field(max_length=500)
    week: int = Field(ge=1, le=60)
    current_grade: float | None = None
    max_grade: float = Field(ge=0)


class Discipline(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    id: int = Field(gt=0)
    name: str = Field(max_length=500)
    department: str = Field(default='', max_length=500)
    teachers: list[str] | None = None
    control_form: str | None = None
    exam_date: str | None = None
    current_grade: float | None = None
    max_grade: float = Field(ge=0)
    events: list[Event] = []


class Snapshot(BaseModel):
    student: Student
    disciplines: list[Discipline]
    syncedAt: str


class Connection(BaseModel):
    connected: bool
    needsReconnect: bool = False
    lastError: str | None = None
    snapshot: Snapshot | None = None


class OrioksService:
    def __init__(self, accounts: AccountService, client=None):
        self.accounts = accounts
        if client is not None:
            self.client = client
        elif not hasattr(accounts, 'engine') and not accounts.settings.orioks_service_url:
            from app.orioks_direct import OrioksClient
            self.client = OrioksClient()
        else:
            self.client = RemoteOrioksClient(
                accounts.settings.orioks_service_url, accounts.settings.orioks_service_token.get_secret_value(),
            )
        self.cipher = None

    def initialize_cipher(self, key_path):
        if self.cipher is not None:
            return
        try:
            key_path.parent.mkdir(parents=True, exist_ok=True)
            if not key_path.exists():
                with NamedTemporaryFile(dir=key_path.parent, delete=False) as file:
                    temporary_key = file.name
                    file.write(AESGCM.generate_key(bit_length=256))
                try:
                    os.link(temporary_key, key_path)
                except FileExistsError:
                    pass
                finally:
                    os.unlink(temporary_key)
            key = key_path.read_bytes()
            if len(key) != 32:
                raise ValueError('Expected a 256-bit key')
            self.cipher = AESGCM(key)
        except (OSError, ValueError):
            raise AccountError(503, 'ORIOKS_KEY_UNAVAILABLE', 'Не удалось открыть ключ шифрования ОРИОКС.') from None

    def initialize(self):
        key_path = self.accounts.settings.orioks_key_path or self.accounts.settings.database_path.parent / 'orioks.key'
        self.initialize_cipher(key_path)
        with self.accounts.transaction() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS orioks_connections (
                    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                    token_encrypted BLOB NOT NULL, snapshot TEXT,
                    needs_reconnect INTEGER NOT NULL DEFAULT 0, last_error TEXT
                );
                CREATE TABLE IF NOT EXISTS orioks_operations (
                    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                    operation_id TEXT NOT NULL, busy_until REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS orioks_connect_attempts (
                    user_id TEXT PRIMARY KEY REFERENCES users(id) ON DELETE CASCADE,
                    window_start REAL NOT NULL, attempts INTEGER NOT NULL
                );
            ''')

    @contextmanager
    def operation(self, user_id):
        operation_id = secrets.token_hex(16)
        with self.accounts.transaction() as db:
            row = db.execute('SELECT busy_until FROM orioks_operations WHERE user_id=?', (user_id,)).fetchone()
            if row and row['busy_until'] > time.time():
                raise AccountError(409, 'ORIOKS_BUSY', 'Обновление ОРИОКС уже выполняется. Подождите немного.')
            db.execute('INSERT OR REPLACE INTO orioks_operations VALUES (?,?,?)', (user_id, operation_id, time.time() + 70))
        try:
            yield time.monotonic() + 45
        finally:
            with self.accounts.transaction() as db:
                db.execute('DELETE FROM orioks_operations WHERE user_id=? AND operation_id=?', (user_id, operation_id))

    def connection(self, user_id):
        with self.accounts.transaction() as db:
            row = db.execute('SELECT * FROM orioks_connections WHERE user_id=?', (user_id,)).fetchone()
        return row

    def status(self, user_id):
        row = self.connection(user_id)
        return Connection(connected=row is not None, needsReconnect=bool(row and row['needs_reconnect']), lastError=row['last_error'] if row else None, snapshot=Snapshot.model_validate_json(row['snapshot']) if row and row['snapshot'] else None)

    def encrypt(self, user_id, token):
        nonce = os.urandom(12)
        return nonce + self.cipher.encrypt(nonce, token.encode(), user_id.encode())

    def decrypt(self, user_id, encrypted):
        try:
            return self.cipher.decrypt(encrypted[:12], encrypted[12:], user_id.encode()).decode()
        except (InvalidTag, ValueError, UnicodeError):
            raise AccountError(503, 'ORIOKS_KEY_UNAVAILABLE', 'Не удалось прочитать ключ подключения ОРИОКС. Проверьте файл ключа шифрования на сервере.') from None

    def fetch_snapshot(self, token, deadline):
        try:
            student = Student.model_validate(self.client.get('/student', token=token, deadline=deadline))
            data = self.client.get('/student/disciplines', token=token, deadline=deadline)
            if not isinstance(data, list) or len(data) > 150:
                raise ValueError('invalid disciplines')
            disciplines = []
            for item in data:
                subject = Discipline.model_validate(item)
                raw_events = self.client.get(f'/student/disciplines/{subject.id}/events', token=token, deadline=deadline)
                if not isinstance(raw_events, list) or len(raw_events) > 1000:
                    raise ValueError('invalid events')
                subject.events = [Event.model_validate(event) for event in raw_events]
                disciplines.append(subject)
            if len({subject.id for subject in disciplines}) != len(disciplines):
                raise ValueError('duplicate discipline')
            return Snapshot(student=student, disciplines=disciplines, syncedAt=datetime.now(timezone.utc).isoformat())
        except (ValidationError, ValueError, TypeError):
            raise AccountError(502, 'ORIOKS_BAD_RESPONSE', 'Структура данных ОРИОКС отличается от ожидаемой. Последняя успешная загрузка сохранена.') from None

    def sync_with_token(self, user_id, token, deadline):
        try:
            snapshot = self.fetch_snapshot(token, deadline)
            with self.accounts.transaction() as db:
                db.execute('UPDATE orioks_connections SET snapshot=?,needs_reconnect=0,last_error=NULL WHERE user_id=?', (snapshot.model_dump_json(), user_id))
                db.execute('UPDATE users SET study_group=? WHERE id=?', (snapshot.student.group, user_id))
        except AccountError as error:
            self.record_error(user_id, error)
            raise

    def request_token(self, data, deadline):
        result = self.client.get('/auth', credentials=(data.login, data.password.get_secret_value()), deadline=deadline)
        token = result.get('token') if isinstance(result, dict) else None
        if not isinstance(token, str) or not re.fullmatch(r'[A-Za-z0-9]{32}', token):
            raise AccountError(502, 'ORIOKS_BAD_RESPONSE', 'ОРИОКС не вернул корректный ключ подключения.')
        return token

    def revoke_token(self, token, deadline):
        try:
            self.client.get('/student/tokens/' + token, token=token, method='DELETE', deadline=deadline)
        except AccountError as error:
            if error.code != 'ORIOKS_AUTH_FAILED':
                raise

    def record_error(self, user_id, error):
        with self.accounts.transaction() as db:
            db.execute('UPDATE orioks_connections SET last_error=?,needs_reconnect=? WHERE user_id=?', (error.message, int(error.code == 'ORIOKS_AUTH_FAILED'), user_id))

    def connect(self, user_id, data):
        with self.operation(user_id) as deadline:
            if self.connection(user_id):
                raise AccountError(409, 'ORIOKS_ALREADY_CONNECTED', 'ОРИОКС уже подключён. Используйте обновление данных.')
            with self.accounts.transaction() as db:
                row = db.execute('SELECT * FROM orioks_connect_attempts WHERE user_id=?', (user_id,)).fetchone()
                now = time.time()
                if row and row['window_start'] > now - 900 and row['attempts'] >= 5:
                    raise AccountError(429, 'TOO_MANY_ATTEMPTS', 'Слишком много попыток подключения. Повторите через 15 минут.')
                attempts = row['attempts'] + 1 if row and row['window_start'] > now - 900 else 1
                db.execute('INSERT OR REPLACE INTO orioks_connect_attempts VALUES (?,?,?)', (user_id, row['window_start'] if attempts > 1 else now, attempts))
            token = self.request_token(data, deadline)
            # Save the newly minted key BEFORE further calls; retrying sync must not mint another.
            try:
                with self.accounts.transaction() as db:
                    db.execute('INSERT INTO orioks_connections (user_id,token_encrypted) VALUES (?,?)', (user_id, self.encrypt(user_id, token)))
            except Exception:
                try:
                    self.client.get('/student/tokens/' + token, token=token, method='DELETE', deadline=deadline)
                except Exception:
                    pass
                raise
            self.sync_with_token(user_id, token, deadline)
        return self.status(user_id)

    def sync(self, user_id):
        with self.operation(user_id) as deadline:
            row = self.connection(user_id)
            if row is None:
                raise AccountError(409, 'ORIOKS_NOT_CONNECTED', 'Сначала подключите ОРИОКС.')
            self.sync_with_token(user_id, self.decrypt(user_id, row['token_encrypted']), deadline)
        return self.status(user_id)

    def disconnect(self, user_id):
        with self.operation(user_id) as deadline:
            row = self.connection(user_id)
            if row:
                token = self.decrypt(user_id, row['token_encrypted'])
                self.revoke_token(token, deadline)
                with self.accounts.transaction() as db:
                    db.execute('DELETE FROM orioks_connections WHERE user_id=?', (user_id,))
                    for table in ('orioks_planning', 'orioks_previews'):
                        if db.execute('SELECT name FROM sqlite_master WHERE type=? AND name=?', ('table', table)).fetchone():
                            db.execute(f'DELETE FROM {table} WHERE user_id=?', (user_id,))


def create_orioks_router(service: OrioksService):
    router = APIRouter(prefix='/api/v1/orioks', tags=['ОРИОКС'])
    bearer = HTTPBearer(auto_error=False)

    def authenticated(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
        if not credentials:
            raise unauthorized()
        return service.accounts.current_user(credentials.credentials)

    User = Annotated[PublicUser, Depends(authenticated)]

    @router.get('/connection', response_model=Connection)
    def status(user: User):
        return service.status(user.id)

    @router.post('/connection', response_model=Connection)
    def connect(data: ConnectInput, user: User):
        return service.connect(user.id, data)

    @router.post('/sync', response_model=Connection)
    def sync(user: User):
        return service.sync(user.id)

    @router.delete('/connection', status_code=204)
    def disconnect(user: User):
        if service.disconnect(user.id) is False:
            return JSONResponse({'upstreamRevoked': False})

    return router
