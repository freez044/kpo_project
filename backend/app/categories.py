"""Категории действующего локального API."""
import sqlite3
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends
from fastapi.security import HTTPBearer
from pydantic import BaseModel, ConfigDict, Field, field_validator
from app.accounts import AccountError, unauthorized


class CategoryInput(BaseModel):
    model_config = ConfigDict(extra='forbid')
    name: str = Field(min_length=1, max_length=100)
    color: str | None = Field(default=None, pattern=r'^#[0-9a-fA-F]{6}$')

    @field_validator('name')
    @classmethod
    def trim_name(cls, value):
        if not value.strip():
            raise ValueError('Укажите название категории')
        return value.strip()


def initialize_categories(db):
    db.execute('''CREATE TABLE IF NOT EXISTS categories (
        id TEXT PRIMARY KEY, user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
        name TEXT NOT NULL, name_key TEXT NOT NULL, color TEXT,
        UNIQUE(user_id,name_key)
    )''')


def owned_category(db, category_id, user_id):
    row = db.execute('SELECT id,name,color FROM categories WHERE id=? AND user_id=?', (str(category_id), user_id)).fetchone()
    if row is None:
        raise AccountError(404, 'NOT_FOUND', 'Категория не найдена.')
    return dict(row)


def create_category_router(accounts):
    router = APIRouter(prefix='/api/v1/categories', tags=['Категории'])
    bearer = HTTPBearer(auto_error=False)

    def authenticated(credentials=Depends(bearer)):
        if not credentials:
            raise unauthorized()
        return accounts.current_user(credentials.credentials)

    @router.get('')
    def listing(user=Depends(authenticated)):
        with accounts.transaction() as db:
            return [dict(row) for row in db.execute('SELECT id,name,color FROM categories WHERE user_id=? ORDER BY name_key', (user.id,))]

    def save(data, user, category_id=None):
        try:
            with accounts.transaction() as db:
                if category_id is None:
                    category_id = str(uuid4())
                    db.execute('INSERT INTO categories VALUES(?,?,?,?,?)', (category_id, user.id, data.name, data.name.casefold(), data.color))
                else:
                    owned_category(db, category_id, user.id)
                    db.execute('UPDATE categories SET name=?,name_key=?,color=? WHERE id=? AND user_id=?', (data.name, data.name.casefold(), data.color, str(category_id), user.id))
                    db.execute('UPDATE tasks SET category=? WHERE category_id=? AND user_id=?', (data.name, str(category_id), user.id))
                return owned_category(db, category_id, user.id)
        except sqlite3.IntegrityError:
            raise AccountError(409, 'CATEGORY_EXISTS', 'Категория с таким названием уже существует.') from None

    @router.post('', status_code=201)
    def create(data: CategoryInput, user=Depends(authenticated)):
        return save(data, user)

    @router.patch('/{category_id}')
    def update(category_id: UUID, data: CategoryInput, user=Depends(authenticated)):
        return save(data, user, category_id)

    @router.delete('/{category_id}', status_code=204)
    def delete(category_id: UUID, user=Depends(authenticated)):
        with accounts.transaction() as db:
            owned_category(db, category_id, user.id)
            db.execute('UPDATE tasks SET category=NULL WHERE category_id=? AND user_id=?', (str(category_id), user.id))
            db.execute('DELETE FROM categories WHERE id=? AND user_id=?', (str(category_id), user.id))

    return router
