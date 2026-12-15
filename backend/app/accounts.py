"""Общие маршруты аккаунтов и локальный адаптер SQLite."""
import hashlib
import hmac
import os
from pathlib import Path
import secrets
import sqlite3
import time
import uuid
from base64 import urlsafe_b64encode
from contextlib import contextmanager
from typing import Annotated
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import jwt
from argon2 import PasswordHasher
from argon2.exceptions import VerificationError
from fastapi import APIRouter, Depends, Header, Request, Response
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, EmailStr, Field, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

DATA_DIR = Path(__file__).resolve().parents[1] / 'data'
ACCESS_SECONDS = 900
REFRESH_SECONDS = 30 * 24 * 60 * 60
REFRESH_RETRY_SECONDS = 15 * 60
REFRESH_RETRY_MATCH = 'refresh_retry_key_hash = :key_hash AND refresh_retry_until > :now'
REFRESH_TOKEN_MATCH = f'''(
    refresh_token_hash = :digest OR
    (previous_refresh_token_hash = :digest AND {REFRESH_RETRY_MATCH})
)'''
RefreshKey = Annotated[str | None, Header(alias='Idempotency-Key', pattern=r'^[A-Za-z0-9_-]{32,128}$')]


class AuthSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=Path(__file__).resolve().parents[2] / '.env', env_prefix='AUTH_', extra='ignore')
    database_path: Path = DATA_DIR / 'accounts.sqlite3'
    attachment_path: Path = DATA_DIR / 'attachments'
    attachments_in_db: bool = False
    secret_path: Path = DATA_DIR / 'jwt.key'
    cookie_secure: bool = False  # Только для локального HTTP; для HTTPS включить.
    allowed_origins: list[str] = ['http://127.0.0.1:5173', 'http://localhost:5173']
    smtp_host: str = ''
    smtp_port: int = Field(default=465, ge=1, le=65535)
    smtp_username: str = ''
    smtp_password: SecretStr = SecretStr('')
    smtp_from: EmailStr | None = None
    smtp_starttls: bool = False  # False: implicit TLS; True: STARTTLS, usually port 587.
    orioks_service_url: str = ''
    orioks_service_token: SecretStr = SecretStr('')
    orioks_key_path: Path | None = None  # Defaults next to the account database.

    @field_validator('smtp_from', mode='before')
    @classmethod
    def optional_smtp_sender(cls, value):
        return value or None


class AccountError(Exception):
    def __init__(self, status: int, code: str, message: str):
        self.status, self.code, self.message = status, code, message


def unauthorized():
    return AccountError(401, 'UNAUTHORIZED', 'Войдите в аккаунт, чтобы продолжить.')


class Credentials(BaseModel):
    model_config = ConfigDict(extra='forbid')
    email: EmailStr = Field(max_length=254)
    password: str = Field(min_length=8, max_length=128)

    @field_validator('email', mode='before')
    @classmethod
    def normalize_email(cls, value):
        return value.strip().lower() if isinstance(value, str) else value


class Registration(Credentials):
    firstName: str = Field(min_length=1, max_length=100)
    lastName: str = Field(min_length=1, max_length=100)
    studyGroup: str | None = Field(default=None, max_length=50)
    timezone: str = Field(default='Europe/Moscow', max_length=64)

    @field_validator('firstName', 'lastName', 'studyGroup', mode='before')
    @classmethod
    def trim_name(cls, value):
        if isinstance(value, str):
            value = value.strip()
            if not value:
                raise ValueError('Пустое поле')
        return value

    @field_validator('timezone')
    @classmethod
    def valid_timezone(cls, value):
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError('Неизвестный часовой пояс')
        return value


class PublicUser(BaseModel):
    id: str
    email: str
    firstName: str
    lastName: str
    studyGroup: str | None
    timezone: str
    aiHistoryEnabled: bool = True
    workdayStart: str = '09:00'
    workdayEnd: str = '22:00'


class ProfilePatch(BaseModel):
    model_config = ConfigDict(extra='forbid')
    firstName: str | None = Field(default=None, min_length=1, max_length=100)
    lastName: str | None = Field(default=None, min_length=1, max_length=100)
    studyGroup: str | None = Field(default=None, max_length=50)
    timezone: str | None = Field(default=None, max_length=64)

    @field_validator('firstName', 'lastName', 'studyGroup', mode='before')
    @classmethod
    def trim_fields(cls, value):
        if isinstance(value, str):
            value = value.strip()
            if value == '':
                return None
        return value

    @field_validator('firstName', 'lastName')
    @classmethod
    def names_required_when_present(cls, value):
        if value is None:
            raise ValueError('Поле не может быть пустым')
        return value

    @field_validator('timezone')
    @classmethod
    def valid_timezone(cls, value):
        if value is None:
            raise ValueError('Поле не может быть пустым')
        try:
            ZoneInfo(value)
        except (ZoneInfoNotFoundError, ValueError):
            raise ValueError('Неизвестный часовой пояс')
        return value


class AuthResult(BaseModel):
    accessToken: str
    expiresIn: int
    user: PublicUser


class AccountService:
    def __init__(self, settings: AuthSettings):
        self.settings = settings
        self.hasher = PasswordHasher(time_cost=3, memory_cost=65536, parallelism=4)
        self.secret = ''
        self.dummy_hash = ''

    def initialize_signing(self):
        self.settings.secret_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            descriptor = os.open(self.settings.secret_path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass
        else:
            with os.fdopen(descriptor, 'w') as f:
                f.write(secrets.token_urlsafe(48))
        self.secret = self.settings.secret_path.read_text().strip()
        if len(self.secret) < 32:
            raise RuntimeError('Некорректный ключ подписи аккаунтов')
        self.dummy_hash = self.hasher.hash(secrets.token_urlsafe(32))

    def initialize(self):
        self.settings.database_path.parent.mkdir(parents=True, exist_ok=True)
        self.initialize_signing()
        with self.transaction() as db:
            db.executescript('''
                CREATE TABLE IF NOT EXISTS users (
                    id TEXT PRIMARY KEY, email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                    password_hash TEXT NOT NULL, first_name TEXT NOT NULL,
                    last_name TEXT NOT NULL, study_group TEXT, timezone TEXT NOT NULL,
                    failed_login_count INTEGER NOT NULL DEFAULT 0,
                    locked_until REAL, created_at REAL NOT NULL
                );
                CREATE TABLE IF NOT EXISTS sessions (
                    id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                    refresh_token_hash TEXT NOT NULL UNIQUE, created_at REAL NOT NULL,
                    expires_at REAL NOT NULL, revoked_at REAL
                );
                CREATE INDEX IF NOT EXISTS sessions_user_idx ON sessions(user_id);
            ''')
            # executescript закрывает начатую транзакцию. Блокируем обновление старой схемы.
            db.execute('BEGIN IMMEDIATE')
            columns = {row['name'] for row in db.execute('PRAGMA table_info(sessions)')}
            for name, kind in (
                ('previous_refresh_token_hash', 'TEXT'),
                ('refresh_retry_key_hash', 'TEXT'),
                ('refresh_retry_until', 'REAL'),
            ):
                if name not in columns:
                    db.execute(f'ALTER TABLE sessions ADD COLUMN {name} {kind}')
            db.execute('CREATE INDEX IF NOT EXISTS sessions_previous_refresh_idx '
                       'ON sessions(previous_refresh_token_hash) WHERE previous_refresh_token_hash IS NOT NULL')

    @contextmanager
    def transaction(self):
        db = sqlite3.connect(self.settings.database_path, timeout=15)
        db.row_factory = sqlite3.Row
        db.execute('PRAGMA foreign_keys=ON')
        try:
            # Сериализация ротации токенов и счётчиков между потоками/процессами.
            db.execute('BEGIN IMMEDIATE')
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    def check_database(self):
        with self.transaction() as db:
            db.execute('SELECT 1 FROM users LIMIT 1')

    @staticmethod
    def public(user):
        return PublicUser(id=user['id'], email=user['email'], firstName=user['first_name'], lastName=user['last_name'], studyGroup=user['study_group'], timezone=user['timezone'])

    @staticmethod
    def digest(token):
        return hashlib.sha256(token.encode()).hexdigest()

    def session_result(self, user, session_id, refresh):
        now = int(time.time())
        profile = self.public(user)
        access = jwt.encode(
            dict(sub=profile.id, sid=str(session_id), iat=now, exp=now + ACCESS_SECONDS,
                 iss='adaptive-planner', aud='planner-web'),
            self.secret, algorithm='HS256',
        )
        return AuthResult(accessToken=access, expiresIn=ACCESS_SECONDS, user=profile), refresh

    def rotated_refresh(self, token: str, key_hash: str | None) -> str:
        if key_hash is None:
            return secrets.token_urlsafe(48)
        # Повторно вычисляем выданный токен по предыдущему токену и ключу попытки.
        message = f'planner-refresh-v1:{key_hash}:{token}'.encode()
        return urlsafe_b64encode(hmac.digest(self.secret.encode(), message, 'sha384')).decode('ascii')

    def retried_refresh(self, token: str, key_hash: str | None, current_hash: str) -> str:
        if self.digest(token) == current_hash:
            return token  # браузер уже мог получить Set-Cookie, но потерять тело ответа
        refresh = self.rotated_refresh(token, key_hash)
        if self.digest(refresh) != current_hash:
            raise unauthorized()
        return refresh

    def issue(self, db, user):
        now = time.time()
        session_id = str(uuid.uuid4())
        refresh = secrets.token_urlsafe(48)
        db.execute('DELETE FROM sessions WHERE expires_at <= ? OR revoked_at IS NOT NULL', (now,))
        db.execute('INSERT INTO sessions (id, user_id, refresh_token_hash, created_at, expires_at) VALUES (?, ?, ?, ?, ?)',
                   (session_id, user['id'], self.digest(refresh), now, now + REFRESH_SECONDS))
        return self.session_result(user, session_id, refresh)

    def register(self, data: Registration):
        password_hash = self.hasher.hash(data.password)
        try:
            with self.transaction() as db:
                user_id = str(uuid.uuid4())
                db.execute('INSERT INTO users (id,email,password_hash,first_name,last_name,study_group,timezone,created_at) VALUES (?,?,?,?,?,?,?,?)', (user_id, str(data.email), password_hash, data.firstName, data.lastName, data.studyGroup, data.timezone, time.time()))
                user = db.execute('SELECT * FROM users WHERE id=?', (user_id,)).fetchone()
                result = self.issue(db, user)
            return result
        except sqlite3.IntegrityError:
            raise AccountError(409, 'EMAIL_TAKEN', 'Этот email уже зарегистрирован. Попробуйте войти.')

    def login(self, data: Credentials):
        error = AccountError(401, 'INVALID_CREDENTIALS', 'Неверный email или пароль.')
        result = None
        with self.transaction() as db:
            user = db.execute('SELECT * FROM users WHERE email=?', (str(data.email),)).fetchone()
            now = time.time()
            if user and user['locked_until'] and user['locked_until'] > now:
                error = AccountError(429, 'TOO_MANY_ATTEMPTS', 'Слишком много попыток. Повторите вход через 15 минут.')
            else:
                try:
                    valid = self.hasher.verify(user['password_hash'] if user else self.dummy_hash, data.password)
                except VerificationError:
                    valid = False
                if user and valid:
                    db.execute('UPDATE users SET failed_login_count=0,locked_until=NULL WHERE id=?', (user['id'],))
                    if self.hasher.check_needs_rehash(user['password_hash']):
                        db.execute('UPDATE users SET password_hash=? WHERE id=?', (self.hasher.hash(data.password), user['id']))
                    result = self.issue(db, user)
                elif user:
                    failures = (0 if user['locked_until'] else user['failed_login_count']) + 1
                    locked_until = now + 900 if failures >= 5 else None
                    db.execute('UPDATE users SET failed_login_count=?,locked_until=? WHERE id=?', (failures, locked_until, user['id']))
                    if locked_until:
                        error = AccountError(429, 'TOO_MANY_ATTEMPTS', 'Слишком много попыток. Повторите вход через 15 минут.')
        # Ошибка выбрасывается после commit: счётчик не должен откатиться.
        if result is None:
            raise error
        return result

    def refresh(self, token: str | None, attempt_key: str | None = None):
        if not token:
            raise unauthorized()
        digest = self.digest(token)
        key_hash = self.digest(attempt_key) if attempt_key else None
        with self.transaction() as db:
            now = time.time()
            session = db.execute(f'''
                SELECT id, user_id, refresh_token_hash, ({REFRESH_RETRY_MATCH}) AS is_retry
                FROM sessions WHERE revoked_at IS NULL AND expires_at > :now AND {REFRESH_TOKEN_MATCH}
            ''', dict(digest=digest, key_hash=key_hash, now=now)).fetchone()
            if session is None:
                raise unauthorized()
            if session['is_retry']:
                refresh = self.retried_refresh(token, key_hash, session['refresh_token_hash'])
            else:
                refresh = self.rotated_refresh(token, key_hash)
                db.execute('''
                    UPDATE sessions SET refresh_token_hash=?, previous_refresh_token_hash=?,
                        refresh_retry_key_hash=?, refresh_retry_until=? WHERE id=?
                ''', (self.digest(refresh), digest if key_hash else None, key_hash,
                      now + REFRESH_RETRY_SECONDS if key_hash else None, session['id']))
            user = db.execute('SELECT * FROM users WHERE id=?', (session['user_id'],)).fetchone()
            return self.session_result(user, session['id'], refresh)

    def current_user(self, token):
        try:
            payload = jwt.decode(token, self.secret, algorithms=['HS256'], issuer='adaptive-planner', audience='planner-web', options={'require': ['sub', 'sid', 'iat', 'exp']})
        except jwt.InvalidTokenError:
            raise unauthorized()
        with self.transaction() as db:
            user = db.execute('SELECT u.* FROM users u JOIN sessions s ON s.user_id=u.id WHERE u.id=? AND s.id=? AND s.revoked_at IS NULL AND s.expires_at>?', (payload['sub'], payload['sid'], time.time())).fetchone()
            if user is None:
                raise unauthorized()
        return self.public(user)

    def update_profile(self, user_id, patch: ProfilePatch):
        values = patch.model_dump(exclude_unset=True)
        if not values:
            with self.transaction() as db:
                row = db.execute('SELECT * FROM users WHERE id=?', (user_id,)).fetchone()
                return self.public(row)
        columns = {'firstName': 'first_name', 'lastName': 'last_name', 'studyGroup': 'study_group', 'timezone': 'timezone'}
        with self.transaction() as db:
            assignment = ', '.join(f'{columns[key]}=?' for key in values)
            db.execute(f'UPDATE users SET {assignment} WHERE id=?', (*values.values(), user_id))
            row = db.execute('SELECT * FROM users WHERE id=?', (user_id,)).fetchone()
            return self.public(row)

    def logout(self, token, attempt_key=None):
        if token:
            with self.transaction() as db:
                db.execute(f'UPDATE sessions SET revoked_at=:now WHERE revoked_at IS NULL AND {REFRESH_TOKEN_MATCH}',
                           dict(now=time.time(), digest=self.digest(token),
                                key_hash=self.digest(attempt_key) if attempt_key else None))


def create_router(service: AccountService, *, local_profile: bool = True):
    router = APIRouter(prefix='/api/v1', tags=['Аккаунты'])
    bearer = HTTPBearer(auto_error=False)

    def authenticated(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
        if not credentials:
            raise unauthorized()
        return service.current_user(credentials.credentials)

    def response_with_cookie(response, result):
        body, refresh = result
        response.set_cookie('refresh_token', refresh, max_age=REFRESH_SECONDS, httponly=True, secure=service.settings.cookie_secure, samesite='strict', path='/api/v1/auth')
        return body

    @router.post('/auth/register', response_model=AuthResult, status_code=201)
    def register(data: Registration, response: Response):
        return response_with_cookie(response, service.register(data))

    @router.post('/auth/login', response_model=AuthResult)
    def login(data: Credentials, response: Response):
        return response_with_cookie(response, service.login(data))

    @router.post('/auth/refresh', response_model=AuthResult)
    def refresh(request: Request, response: Response, attempt_key: RefreshKey = None):
        return response_with_cookie(response, service.refresh(request.cookies.get('refresh_token'), attempt_key))

    @router.post('/auth/logout', status_code=204)
    def logout(request: Request, response: Response, attempt_key: RefreshKey = None):
        service.logout(request.cookies.get('refresh_token'), attempt_key)
        response.delete_cookie('refresh_token', path='/api/v1/auth', httponly=True, secure=service.settings.cookie_secure, samesite='strict')

    @router.get('/me', response_model=PublicUser)
    def me(user: Annotated[PublicUser, Depends(authenticated)]):
        return user

    if local_profile:
        @router.patch('/me', response_model=PublicUser)
        def update_me(data: ProfilePatch, user: Annotated[PublicUser, Depends(authenticated)]):
            return service.update_profile(user.id, data)

    return router
