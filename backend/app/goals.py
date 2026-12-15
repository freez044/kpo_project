"""Цели локального планировщика: записи и связи принадлежат пользователю."""
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends
from fastapi.security import HTTPBearer
from pydantic import BaseModel, ConfigDict, StringConstraints
from app.accounts import AccountError, PublicUser, unauthorized


class GoalInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]


def initialize_goals(db):
    db.execute('''CREATE TABLE IF NOT EXISTS goals (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        title TEXT NOT NULL
    )''')
    db.execute('CREATE INDEX IF NOT EXISTS goals_owner_idx ON goals(user_id)')


def owned_goal(db, goal_id, user_id):
    row = db.execute('SELECT id,title FROM goals WHERE id=? AND user_id=?', (str(goal_id), user_id)).fetchone()
    if row is None:
        raise AccountError(404, 'NOT_FOUND', 'Цель не найдена.')
    return dict(row)


def create_goal_router(accounts):
    router = APIRouter(prefix='/api/v1/goals', tags=['Цели'])
    bearer = HTTPBearer(auto_error=False)

    def authenticated(credentials=Depends(bearer)):
        if not credentials:
            raise unauthorized()
        return accounts.current_user(credentials.credentials)

    User = Annotated[PublicUser, Depends(authenticated)]

    @router.get('')
    def list_goals(user: User):
        with accounts.transaction() as db:
            return [dict(row) for row in db.execute('SELECT id,title FROM goals WHERE user_id=? ORDER BY rowid', (user.id,))]

    @router.post('', status_code=201)
    def create_goal(data: GoalInput, user: User):
        goal_id = str(uuid4())
        with accounts.transaction() as db:
            db.execute('INSERT INTO goals(id,user_id,title) VALUES(?,?,?)', (goal_id, user.id, data.title))
        return {'id': goal_id, 'title': data.title}

    @router.patch('/{goal_id}')
    def rename_goal(goal_id: UUID, data: GoalInput, user: User):
        with accounts.transaction() as db:
            owned_goal(db, goal_id, user.id)
            db.execute('UPDATE goals SET title=? WHERE id=? AND user_id=?', (data.title, str(goal_id), user.id))
            return owned_goal(db, goal_id, user.id)

    @router.delete('/{goal_id}', status_code=204)
    def delete_goal(goal_id: UUID, user: User):
        with accounts.transaction() as db:
            owned_goal(db, goal_id, user.id)
            db.execute('DELETE FROM goals WHERE id=? AND user_id=?', (str(goal_id), user.id))

    return router
