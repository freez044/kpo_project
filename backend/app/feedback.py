"""Локальное, привязанное к владельцу хранилище обращений."""
import time
import uuid
from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.accounts import AccountError, AccountService, PublicUser, unauthorized


class FeedbackInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    subject: str = Field(min_length=3, max_length=200)
    message: str = Field(min_length=10, max_length=5000)

    @field_validator('subject', 'message')
    @classmethod
    def not_blank(cls, value):
        value = value.strip()
        if not value:
            raise ValueError('Поле не может быть пустым')
        return value


class FeedbackService:
    def __init__(self, accounts: AccountService):
        self.accounts = accounts

    def initialize(self):
        with self.accounts.transaction() as db:
            db.execute('''CREATE TABLE IF NOT EXISTS feedback (
                id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                subject TEXT NOT NULL, message TEXT NOT NULL, created_at REAL NOT NULL
            )''')
            db.execute('CREATE INDEX IF NOT EXISTS feedback_owner_created_idx ON feedback(user_id, created_at)')

    def create(self, data: FeedbackInput, user_id: str):
        now = time.time()
        with self.accounts.transaction() as db:
            recent = db.execute('SELECT created_at FROM feedback WHERE user_id=? ORDER BY created_at DESC LIMIT 1', (user_id,)).fetchone()
            if recent and now - recent['created_at'] < 30:
                raise AccountError(429, 'RATE_LIMITED', 'Повторное обращение можно отправить через несколько секунд.')
            item_id = str(uuid.uuid4())
            db.execute('INSERT INTO feedback (id,user_id,subject,message,created_at) VALUES (?,?,?,?,?)', (item_id, user_id, data.subject, data.message, now))
        return {'id': item_id, 'createdAt': now}


def create_feedback_router(service: FeedbackService):
    router = APIRouter(prefix='/api/v1/feedback', tags=['Обратная связь'])
    bearer = HTTPBearer(auto_error=False)

    def authenticated(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
        if not credentials:
            raise unauthorized()
        return service.accounts.current_user(credentials.credentials)

    @router.post('', status_code=201)
    def create_feedback(data: FeedbackInput, user: Annotated[PublicUser, Depends(authenticated)]):
        return service.create(data, user.id)

    return router
