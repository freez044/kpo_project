"""PostgreSQL accounts and device sessions."""
import secrets
import time
from datetime import datetime, timezone
from uuid import UUID

import jwt
from argon2.exceptions import VerificationError
from sqlalchemy import select, text
from sqlalchemy.orm import Session

from app.accounts import (
    ACCESS_SECONDS, REFRESH_SECONDS, AccountError, AccountService, AuthResult,
    PublicUser, unauthorized,
)
from app.db.errors import ConflictError
from app.db.models import User
from app.db.repositories.users import UserRepository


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

    def issue(self, db, user, session_id=None):
        now = int(time.time())
        refresh = secrets.token_urlsafe(48)
        if session_id is None:
            session_id = db.execute(text("""
                INSERT INTO planner.sessions (user_id, refresh_token_hash, expires_at)
                VALUES (:uid, :digest, now() + make_interval(secs => :ttl))
                RETURNING id
            """), dict(uid=user.id, digest=self.digest(refresh), ttl=REFRESH_SECONDS)).scalar_one()
        else:
            db.execute(text("""
                UPDATE planner.sessions SET refresh_token_hash=:digest, last_used_at=now()
                WHERE id=:id
            """), dict(id=session_id, digest=self.digest(refresh)))
        access = jwt.encode(
            dict(sub=str(user.id), sid=str(session_id), iat=now, exp=now + ACCESS_SECONDS,
                 iss='adaptive-planner', aud='planner-web'),
            self.secret, algorithm='HS256',
        )
        return AuthResult(accessToken=access, expiresIn=ACCESS_SECONDS, user=self.public(user)), refresh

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

    def refresh(self, token):
        if not token:
            raise unauthorized()
        with Session(self.engine) as db, db.begin():
            session = db.execute(text("""
                SELECT id, user_id FROM planner.sessions WHERE refresh_token_hash=:digest
                AND revoked_at IS NULL AND expires_at > now() FOR UPDATE
            """), dict(digest=self.digest(token))).one_or_none()
            if session is None:
                raise unauthorized()
            return self.issue(db, UserRepository(db).get(session.user_id), session.id)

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

    def logout(self, token):
        if token:
            with self.engine.begin() as db:
                db.execute(text("""
                    UPDATE planner.sessions SET revoked_at=now()
                    WHERE refresh_token_hash=:digest AND revoked_at IS NULL
                """), dict(digest=self.digest(token)))

