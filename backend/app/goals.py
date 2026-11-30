"""Цели локального планировщика: записи и связи принадлежат пользователю."""
from typing import Annotated
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends
from fastapi.security import HTTPBearer
from pydantic import BaseModel, ConfigDict, StringConstraints, Field, AwareDatetime, field_validator
from app.accounts import AccountError, PublicUser, unauthorized
from app.categories import initialize_categories, owned_category
from app.enums.statuses import GoalStatus


class GoalInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]

    description: str = Field(default='', max_length=10000)
    status: GoalStatus = GoalStatus.ACTIVE
    deadline: AwareDatetime | None = None
    categoryId: UUID | None = None
    durationMinutes: int | None = Field(default=None, ge=1, le=1440)


class GoalPatch(BaseModel):
    model_config = ConfigDict(extra='forbid')
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)] | None = None
    description: str | None = Field(default=None, max_length=10000)
    status: GoalStatus | None = None
    deadline: AwareDatetime | None = None
    categoryId: UUID | None = None
    durationMinutes: int | None = Field(default=None, ge=1, le=1440)

    @field_validator('title', 'description', 'status')
    @classmethod
    def nonnull(cls, value):
        if value is None:
            raise ValueError('Поле не может быть пустым')
        return value


def initialize_goals(db):
    initialize_categories(db)
    db.execute('''CREATE TABLE IF NOT EXISTS goals (
        id TEXT PRIMARY KEY,
        user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        title TEXT NOT NULL
    )''')
    db.execute('CREATE INDEX IF NOT EXISTS goals_owner_idx ON goals(user_id)')
    columns = {row['name'] for row in db.execute('PRAGMA table_info(goals)')}
    for name, declaration in [('description', "TEXT NOT NULL DEFAULT ''"), ('status', "TEXT NOT NULL DEFAULT 'ACTIVE'"), ('deadline', 'TEXT'), ('category_id', 'TEXT REFERENCES categories(id) ON DELETE SET NULL'), ('duration_minutes', 'INTEGER')]:
        if name not in columns:
            db.execute(f'ALTER TABLE goals ADD COLUMN {name} {declaration}')


def serialize_goal(row):
    return dict(id=row['id'], title=row['title'], description=row['description'], status=row['status'], deadline=row['deadline'], categoryId=row['category_id'], durationMinutes=row['duration_minutes'])


def goal_values(db, data, user_id):
    values = data.model_dump(mode='json', exclude_unset=True)
    if values.get('categoryId'):
        owned_category(db, values['categoryId'], user_id)
    columns = {'categoryId': 'category_id', 'durationMinutes': 'duration_minutes'}
    return {columns.get(key, key): value for key, value in values.items()}


def owned_goal(db, goal_id, user_id):
    row = db.execute('SELECT * FROM goals WHERE id=? AND user_id=?', (str(goal_id), user_id)).fetchone()
    if row is None:
        raise AccountError(404, 'NOT_FOUND', 'Цель не найдена.')
    return serialize_goal(row)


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
            return [serialize_goal(row) for row in db.execute('SELECT * FROM goals WHERE user_id=? ORDER BY rowid', (user.id,))]

    @router.post('', status_code=201)
    def create_goal(data: GoalInput, user: User):
        goal_id = str(uuid4())
        with accounts.transaction() as db:
            values = goal_values(db, data, user.id)
            columns = ','.join(values)
            placeholders = ','.join('?' for _ in values)
            db.execute(f'INSERT INTO goals(id,user_id,{columns}) VALUES(?,?,{placeholders})', (goal_id, user.id, *values.values()))
            return owned_goal(db, goal_id, user.id)

    @router.patch('/{goal_id}')
    def rename_goal(goal_id: UUID, data: GoalPatch, user: User):
        with accounts.transaction() as db:
            owned_goal(db, goal_id, user.id)
            values = goal_values(db, data, user.id)
            if values:
                assignment = ','.join(f'{column}=?' for column in values)
                db.execute(f'UPDATE goals SET {assignment} WHERE id=? AND user_id=?', (*values.values(), str(goal_id), user.id))
            return owned_goal(db, goal_id, user.id)

    @router.get('/{goal_id}/deletion-preview')
    def deletion_preview(goal_id: UUID, user: User):
        with accounts.transaction() as db:
            owned_goal(db, goal_id, user.id)
            tasks = db.execute('SELECT count(*) FROM tasks WHERE goal_id=? AND user_id=?', (str(goal_id), user.id)).fetchone()[0]
            return {'tasks': tasks, 'files': 0}

    @router.delete('/{goal_id}', status_code=204)
    def delete_goal(goal_id: UUID, user: User):
        with accounts.transaction() as db:
            owned_goal(db, goal_id, user.id)
            db.execute('DELETE FROM goals WHERE id=? AND user_id=?', (str(goal_id), user.id))

    return router
