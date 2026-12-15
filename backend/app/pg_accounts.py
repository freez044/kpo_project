"""PostgreSQL accounts and device sessions."""
import secrets
from datetime import datetime, timezone
from uuid import UUID

import jwt
from argon2.exceptions import VerificationError
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.accounts import (
    REFRESH_RETRY_SECONDS, REFRESH_SECONDS, AccountError, AccountService, PublicUser, unauthorized,
)
from app.db.errors import ConflictError
from app.db.models import User
from app.db.repositories.users import UserRepository


REFRESH_RETRY_MATCH = 'refresh_retry_key_hash = :key_hash AND refresh_retry_until > now()'
REFRESH_TOKEN_MATCH = f'''(
    refresh_token_hash = :digest OR
    (previous_refresh_token_hash = :digest AND {REFRESH_RETRY_MATCH})
)'''


class PostgresAccounts(AccountService):
    def __init__(self, settings, engine):
        super().__init__(settings)
        self.engine = engine

    def initialize(self):
        self.initialize_signing()
        self.check_database()

    def check_database(self):
        with self.engine.connect() as connection:
            connection.execute(text('SELECT id FROM planner.users LIMIT 0'))

    @staticmethod
    def public(user):
        return PublicUser(
            id=str(user.id), email=user.email, firstName=user.first_name,
            lastName=user.last_name, studyGroup=user.study_group, timezone=user.timezone,
            aiHistoryEnabled=user.ai_history_enabled,
            workdayStart=user.workday_start.strftime('%H:%M'), workdayEnd=user.workday_end.strftime('%H:%M'),
        )

    def issue(self, db, user):
        refresh = secrets.token_urlsafe(48)
        session_id = db.execute(text("""
            INSERT INTO planner.sessions (user_id, refresh_token_hash, expires_at)
            VALUES (:uid, :digest, now() + make_interval(secs => :ttl))
            RETURNING id
        """), dict(uid=user.id, digest=self.digest(refresh), ttl=REFRESH_SECONDS)).scalar_one()
        return self.session_result(user, session_id, refresh)

    def register(self, data):
        password_hash = self.hasher.hash(data.password)
        try:
            with Session(self.engine) as db, db.begin():
                user = UserRepository(db).create(dict(
                    email=str(data.email), password_hash=password_hash,
                    first_name=data.firstName, last_name=data.lastName,
                    study_group=data.studyGroup, timezone=data.timezone,
                ))
                return self.issue(db, user)
        except ConflictError as exc:
            if exc.constraint != 'users_email_key':
                raise
            raise AccountError(409, 'EMAIL_TAKEN', 'Этот email уже зарегистрирован.') from exc

    def verify(self, password, password_hash):
        try:
            return self.hasher.verify(password_hash, password)
        except VerificationError:
            return False

    def login(self, data):
        error = AccountError(401, 'INVALID_CREDENTIALS', 'Неверный email или пароль.')
        with Session(self.engine) as db, db.begin():
            user = db.scalar(select(User).where(User.email == str(data.email)).with_for_update())
            now = datetime.now(timezone.utc)
            if user is not None and user.locked_until and user.locked_until > now:
                raise AccountError(429, 'TOO_MANY_ATTEMPTS', 'Повторите вход через 15 минут.')
            valid = self.verify(data.password, user.password_hash if user else self.dummy_hash)
            if user is not None and valid:
                db.execute(text('CALL planner.register_login_success(:uid)'), dict(uid=user.id))
                if self.hasher.check_needs_rehash(user.password_hash):
                    user.password_hash = self.hasher.hash(data.password)
                return self.issue(db, user)
            if user is not None:
                db.execute(text('CALL planner.register_login_failure(:uid)'), dict(uid=user.id))
                db.refresh(user)
                if user.locked_until and user.locked_until > now:
                    error = AccountError(429, 'TOO_MANY_ATTEMPTS', 'Повторите вход через 15 минут.')
        raise error

    def refresh(self, token, attempt_key=None):
        if not token:
            raise unauthorized()
        digest = self.digest(token)
        key_hash = self.digest(attempt_key) if attempt_key else None
        with Session(self.engine) as db, db.begin():
            session = db.execute(text(f"""
                SELECT id, user_id, refresh_token_hash, ({REFRESH_RETRY_MATCH}) AS is_retry
                FROM planner.sessions WHERE revoked_at IS NULL AND expires_at > now()
                AND {REFRESH_TOKEN_MATCH} FOR UPDATE
            """), dict(digest=digest, key_hash=key_hash)).one_or_none()
            if session is None:
                raise unauthorized()
            if session.is_retry:
                refresh = self.retried_refresh(token, key_hash, session.refresh_token_hash)
            else:
                refresh = self.rotated_refresh(token, key_hash)
                db.execute(text("""
                    UPDATE planner.sessions SET refresh_token_hash=:new_hash, last_used_at=now(),
                        previous_refresh_token_hash=:previous_hash, refresh_retry_key_hash=:key_hash,
                        refresh_retry_until=now() + make_interval(secs => :retry_seconds)
                    WHERE id=:id
                """), dict(id=session.id, new_hash=self.digest(refresh), key_hash=key_hash,
                           previous_hash=digest if key_hash else None,
                           retry_seconds=REFRESH_RETRY_SECONDS if key_hash else None))
            return self.session_result(UserRepository(db).get(session.user_id), session.id, refresh)

    def claims(self, token):
        try:
            payload = jwt.decode(
                token, self.secret, algorithms=['HS256'], issuer='adaptive-planner',
                audience='planner-web', options={'require': ['sub', 'sid', 'iat', 'exp']},
            )
            return UUID(payload['sub']), UUID(payload['sid'])
        except (jwt.InvalidTokenError, ValueError, TypeError):
            raise unauthorized() from None

    def current_user(self, token):
        user_id, session_id = self.claims(token)
        with Session(self.engine) as db:
            user = db.scalar(select(User).where(User.id == user_id).where(text("""
                EXISTS (SELECT 1 FROM planner.sessions WHERE id=:sid AND user_id=:uid
                        AND revoked_at IS NULL AND expires_at > now())
            """).bindparams(sid=session_id, uid=user_id)))
            if user is None:
                raise unauthorized()
            return self.public(user)

    def logout(self, token, attempt_key=None):
        if token:
            with self.engine.begin() as db:
                db.execute(text(f"""
                    UPDATE planner.sessions SET revoked_at=now()
                    WHERE revoked_at IS NULL AND {REFRESH_TOKEN_MATCH}
                """), dict(digest=self.digest(token), key_hash=self.digest(attempt_key) if attempt_key else None))

