"""Account-owned feedback in PostgreSQL."""
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.feedback import FEEDBACK_COOLDOWN, feedback_limited
from app.routers.sync import lock_planner


class PostgresFeedbackService:
    def __init__(self, accounts):
        self.accounts = accounts

    def create(self, data, user_id: str):
        owner = UUID(user_id)
        with Session(self.accounts.engine) as db, db.begin():
            lock_planner(db, owner)
            recent = db.scalar(text("""
                SELECT created_at > clock_timestamp() - make_interval(secs => :cooldown)
                FROM planner.feedback WHERE user_id=:owner ORDER BY created_at DESC LIMIT 1
            """), dict(owner=owner, cooldown=FEEDBACK_COOLDOWN))
            if recent:
                raise feedback_limited()
            row = db.execute(text("""
                INSERT INTO planner.feedback (user_id, subject, message, created_at)
                VALUES (:owner, :subject, :message, clock_timestamp())
                RETURNING id, created_at
            """), dict(owner=owner, subject=data.subject, message=data.message)).one()
            return {'id': str(row.id), 'createdAt': row.created_at.timestamp()}
