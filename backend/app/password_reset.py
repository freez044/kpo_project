"""Одноразовые коды восстановления и SMTP с обязательным TLS."""
import hashlib
import hmac
import logging
import secrets
import smtplib
import ssl
import time
import uuid
from email.message import EmailMessage

from fastapi import APIRouter, BackgroundTasks, Request, Response
from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator
from app.accounts import AccountError, AccountService, AuthSettings, Credentials

CODE_LIFETIME = 600
CODE_ATTEMPTS = 5
LIMIT_WINDOW = 3600
REQUEST_COOLDOWN = 60
GENERIC_MESSAGE = 'Если аккаунт с таким email существует, письмо с кодом будет отправлено. Код действует 10 минут.'
INVALID_CODE = 'Неверный или истёкший код. Проверьте его или запросите новый.'
logger = logging.getLogger(__name__)


class ResetEmail(BaseModel):
    model_config = ConfigDict(extra='forbid')
    email: EmailStr = Field(max_length=254)
    normalize_email = field_validator('email', mode='before')(Credentials.normalize_email.__func__)


class ResetConfirm(ResetEmail):
    code: str = Field(pattern=r'^[0-9]{6}$')
    newPassword: str = Field(min_length=8, max_length=128)


class ResetMessage(BaseModel):
    message: str
    retryAfter: int = REQUEST_COOLDOWN


class SMTPMailer:
    def __init__(self, settings: AuthSettings):
        self.settings = settings

    @property
    def configured(self):
        s = self.settings
        return bool(s.smtp_host and s.smtp_from and s.smtp_username and s.smtp_password.get_secret_value())

    def send_code(self, email: str, code: str):
        s = self.settings
        message = EmailMessage()
        message['Subject'] = 'Код для восстановления пароля · Adaptive AI Planner'
        message['From'] = str(s.smtp_from)
        message['To'] = email
        message.set_content(f'Ваш код восстановления пароля: {code}\n\nКод действует 10 минут и может быть использован один раз.\nНикому не сообщайте этот код.\n\nЕсли вы не запрашивали сброс пароля, проигнорируйте письмо: ваш пароль не изменился.\n\nAdaptive AI Planner')
        context = ssl.create_default_context()
        client_type = smtplib.SMTP if s.smtp_starttls else smtplib.SMTP_SSL
        options = {} if s.smtp_starttls else {'context': context}
        with client_type(s.smtp_host, s.smtp_port, timeout=10, **options) as client:
            if s.smtp_starttls:
                client.ehlo()
                client.starttls(context=context)
                client.ehlo()
            client.login(s.smtp_username, s.smtp_password.get_secret_value())
            refused = client.send_message(message)
            if refused:
                raise smtplib.SMTPException('Recipient refused')


def rate_limited():
    return AccountError(429, 'TOO_MANY_ATTEMPTS', 'Слишком много запросов. Подождите и попробуйте позже.')


class SQLitePasswordResetStore:
    def __init__(self, accounts):
        self.accounts = accounts

    def transaction(self):
        return self.accounts.transaction()

    def initialize(self):
        with self.transaction() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS password_resets (
                    id TEXT PRIMARY KEY, user_id TEXT NOT NULL UNIQUE REFERENCES users(id) ON DELETE CASCADE,
                    code_hash TEXT NOT NULL, created_at REAL NOT NULL, expires_at REAL NOT NULL,
                    attempts INTEGER NOT NULL DEFAULT 0, delivered INTEGER NOT NULL DEFAULT 0,
                    used_at REAL
                );
                CREATE TABLE IF NOT EXISTS password_reset_limits (
                    key TEXT PRIMARY KEY, window_start REAL NOT NULL,
                    count INTEGER NOT NULL, next_allowed REAL NOT NULL
                );
            """)

    def consume_limits(self, db, rules, now):
        cutoff = now - LIMIT_WINDOW
        db.execute('DELETE FROM password_reset_limits WHERE window_start <= ?', (cutoff,))
        for key, maximum, cooldown in rules:
            row = db.execute('SELECT * FROM password_reset_limits WHERE key=?', (key,)).fetchone()
            if row and (row['count'] >= maximum or (cooldown and row['next_allowed'] > now)):
                raise rate_limited()
            count = row['count'] + 1 if row else 1
            start = row['window_start'] if row else now
            next_allowed = max(row['next_allowed'], now + cooldown) if row else now + cooldown
            db.execute('INSERT OR REPLACE INTO password_reset_limits VALUES (?,?,?,?)',
                       (key, start, count, next_allowed))

    def lock_user(self, db, email):
        row = db.execute('SELECT id FROM users WHERE email=?', (email,)).fetchone()
        return row['id'] if row else None

    def get_challenge(self, db, user_id):
        return db.execute('SELECT * FROM password_resets WHERE user_id=?', (user_id,)).fetchone()

    def save_challenge(self, db, user_id, challenge_id, digest, created_at, expires_at):
        db.execute('DELETE FROM password_resets WHERE user_id=?', (user_id,))
        db.execute('INSERT INTO password_resets (id,user_id,code_hash,created_at,expires_at) VALUES (?,?,?,?,?)',
                   (challenge_id, user_id, digest, created_at, expires_at))

    def finish_delivery(self, db, challenge_id, delivered, now):
        if delivered:
            db.execute('UPDATE password_resets SET delivered=1 WHERE id=? AND used_at IS NULL', (challenge_id,))
        else:
            self.mark_used(db, challenge_id, now)

    def mark_used(self, db, challenge_id, now):
        db.execute('UPDATE password_resets SET used_at=? WHERE id=? AND used_at IS NULL', (now, challenge_id))

    def record_failure(self, db, challenge_id):
        db.execute('UPDATE password_resets SET attempts=attempts+1 WHERE id=?', (challenge_id,))

    def reset_password(self, db, user_id, password_hash, now):
        db.execute('UPDATE users SET password_hash=?,failed_login_count=0,locked_until=NULL WHERE id=?',
                   (password_hash, user_id))
        db.execute('UPDATE sessions SET revoked_at=? WHERE user_id=? AND revoked_at IS NULL', (now, user_id))


class PasswordResetService:
    def __init__(self, accounts: AccountService, mailer=None, *, store=None):
        self.accounts = accounts
        self.mailer = mailer if mailer is not None else SMTPMailer(accounts.settings)
        self.store = store if store is not None else SQLitePasswordResetStore(accounts)

    def initialize(self):
        self.store.initialize()

    def digest(self, value):
        return hmac.new(self.accounts.secret.encode(), value.encode(), hashlib.sha256).hexdigest()

    def consume_quota(self, email, ip, kind):
        now = time.time()
        request = kind == 'request'
        rules = [
            (self.digest(f'{kind}:email:{email}'), 3 if request else 20, REQUEST_COOLDOWN if request else 0),
            (self.digest(f'{kind}:ip:{ip}'), 20 if request else 100, 0),
        ]
        with self.store.transaction() as db:
            self.store.consume_limits(db, rules, now)
        return now

    def request_code(self, email, ip):
        if not self.mailer.configured:
            raise AccountError(503, 'MAIL_UNAVAILABLE', 'Восстановление пароля пока недоступно: отправка писем не настроена.')
        return self.consume_quota(email, ip, 'request')

    def issue_and_deliver(self, email, requested_at):
        try:
            challenge = self.issue(email, requested_at)
            if challenge is None:
                return
            identifier, code = challenge
            delivered = False
            try:
                self.mailer.send_code(email, code)
                delivered = True
            except Exception:
                logger.error('Password reset email could not be delivered')
            with self.store.transaction() as db:
                self.store.finish_delivery(db, identifier, delivered, time.time())
        except Exception:
            # A background failure must not log credentials, recipients or codes.
            logger.error('Password reset delivery could not be processed')

    def issue(self, email, requested_at):
        with self.store.transaction() as db:
            user_id = self.store.lock_user(db, email)
            if user_id is None or requested_at + CODE_LIFETIME <= time.time():
                return None
            previous = self.store.get_challenge(db, user_id)
            if previous and previous['created_at'] >= requested_at:
                return None
            identifier = str(uuid.uuid4())
            value = secrets.randbelow(1_000_000)
            code = f'{value:06d}'
            if previous and hmac.compare_digest(previous['code_hash'], self.digest(f"{previous['id']}:{code}")):
                code = f'{(value + 1 + secrets.randbelow(999_999)) % 1_000_000:06d}'
            self.store.save_challenge(db, user_id, identifier, self.digest(f'{identifier}:{code}'),
                                      requested_at, requested_at + CODE_LIFETIME)
        return identifier, code

    def confirm(self, data: ResetConfirm, ip):
        email = str(data.email)
        self.consume_quota(email, ip, 'confirm')
        # Equalize password hashing for valid and invalid codes, after reserving the quota.
        password_hash = self.accounts.hasher.hash(data.newPassword)
        with self.store.transaction() as db:
            user_id = self.store.lock_user(db, email)
            row = self.store.get_challenge(db, user_id) if user_id is not None else None
            now = time.time()
            usable = bool(row and row['delivered'] and row['used_at'] is None
                          and row['expires_at'] > now and row['attempts'] < CODE_ATTEMPTS)
            expected = row['code_hash'] if row else self.digest('dummy')
            candidate = self.digest(f"{row['id'] if row else ''}:{data.code}")
            matches = hmac.compare_digest(expected, candidate)
            if usable and matches:
                self.store.reset_password(db, user_id, password_hash, now)
                self.store.mark_used(db, row['id'], now)
                return
            if usable:
                self.store.record_failure(db, row['id'])
        raise AccountError(400, 'INVALID_RESET_CODE', INVALID_CODE)


def create_reset_router(service: PasswordResetService):
    router = APIRouter(prefix='/api/v1/auth', tags=['Восстановление пароля'])

    @router.post('/password/request', response_model=ResetMessage, status_code=202)
    def request_code(data: ResetEmail, request: Request, background: BackgroundTasks):
        email = str(data.email)
        requested_at = service.request_code(email, request.client.host if request.client else 'unknown')
        background.add_task(service.issue_and_deliver, email, requested_at)
        return ResetMessage(message=GENERIC_MESSAGE)

    @router.post('/password/reset', status_code=204)
    def reset(data: ResetConfirm, request: Request, response: Response):
        service.confirm(data, request.client.host if request.client else 'unknown')
        response.delete_cookie('refresh_token', path='/api/v1/auth', httponly=True, secure=service.accounts.settings.cookie_secure, samesite='strict')

    return router
