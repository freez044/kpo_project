"""Optimistic, account-scoped synchronization of planner records."""
from hashlib import sha256
import json
from typing import Annotated, Literal
from uuid import UUID

from fastapi import BackgroundTasks, Header, Request, Response
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import insert, select, text

from app.accounts import AccountError
from app.db.errors import guarded_write
from app.db.models import Category, Goal, Task
from app.db.repositories.categories import CategoryRepository
from app.db.repositories.goals import GoalRepository
from app.db.repositories.tasks import TaskRepository

Entity = Literal['categories', 'goals', 'tasks', 'notes', 'calendarEvents', 'scheduleItems']


class Change(BaseModel):
    model_config = ConfigDict(extra='forbid')
    entity: Entity
    id: UUID
    operation: Literal['create', 'update', 'delete']
    data: dict = Field(default_factory=dict)


class Batch(BaseModel):
    model_config = ConfigDict(extra='forbid')
    accountId: UUID
    changes: Annotated[list[Change], Field(min_length=1, max_length=250)]


def lock_planner(db, owner):
    result = db.execute(text('SELECT id FROM planner.users WHERE id=:owner FOR NO KEY UPDATE'),
                        {'owner': owner}).scalar_one_or_none()
    if result is None:
        raise AccountError(401, 'UNAUTHORIZED', 'Войдите в аккаунт.')


def install_sync_routes(router, DB, Owner, enqueue_schedule):
    from app.routers.planner import (
        CategoryChanges, CategoryCreate, EventChanges, EventCreate, GoalChanges, GoalCreate,
        IntervalChanges, IntervalCreate, NoteChanges, NoteCreate, TaskChanges, TaskCreate,
        delete_record, row_json, write_record,
    )

    definitions = {
        'categories': (Category, CategoryRepository, CategoryCreate, CategoryChanges),
        'goals': (Goal, GoalRepository, GoalCreate, GoalChanges),
        'tasks': (Task, TaskRepository, TaskCreate, TaskChanges),
        'notes': ('notes', None, NoteCreate, NoteChanges),
        'calendarEvents': ('calendar_events', None, EventCreate, EventChanges),
        'scheduleItems': ('schedule_items', None, IntervalCreate, IntervalChanges),
    }

    def snapshot(db, owner):
        records = {}
        for entity, (model, repo, create_schema, _) in definitions.items():
            if repo:
                entries = db.scalars(select(model).where(model.user_id == owner).order_by(model.id))
                rows = ({'id': row.id, **{key: getattr(row, key) for key in create_schema.model_fields}}
                        for row in entries)
            else:
                rows = db.execute(text(f'SELECT * FROM planner.{model} WHERE user_id=:owner ORDER BY id'),
                                  {'owner': owner}).mappings()
                rows = ({'id': row['id'], **{key: row[key] for key in create_schema.model_fields}}
                        for row in rows)
            records[entity] = [row_json(row) for row in rows]
        records = jsonable_encoder(records)
        encoded = json.dumps(records, sort_keys=True, ensure_ascii=False, separators=(',', ':'))
        return records, '"' + sha256(encoded.encode()).hexdigest() + '"'

    def apply(db, owner, change):
        model, repo, create_schema, update_schema = definitions[change.entity]
        if change.operation == 'delete':
            if change.data:
                raise AccountError(422, 'VALIDATION_ERROR', 'При удалении data должно быть пустым.')
            if repo:
                repo(db).delete(owner, change.id)
            else:
                delete_record(db, model, owner, change.id)
            return
        schema = create_schema if change.operation == 'create' else update_schema
        try:
            values = schema.model_validate(change.data).model_dump(exclude_unset=True)
        except ValidationError:
            raise AccountError(422, 'VALIDATION_ERROR', 'Некорректные поля синхронизации.') from None
        if change.operation == 'update':
            if repo:
                repo(db).update(owner, change.id, values)
            else:
                write_record(db, model, owner, values, change.id)
            return
        with guarded_write(db):
            if repo:
                db.execute(insert(model).values(id=change.id, user_id=owner, **values))
            else:
                columns = ', '.join(['id', 'user_id', *values])
                binds = ', '.join(':' + name for name in ['id', 'user_id', *values])
                db.execute(text(f'INSERT INTO planner.{model} ({columns}) VALUES ({binds})'),
                           dict(id=change.id, user_id=owner, **values))

    @router.get('/sync', tags=['Синхронизация'])
    def pull(response: Response, db: DB, owner: Owner):
        lock_planner(db, owner)
        records, revision = snapshot(db, owner)
        response.headers['ETag'] = revision
        return {'accountId': owner, 'records': records, 'revision': revision}

    @router.post('/sync', tags=['Синхронизация'])
    def push(batch: Batch, response: Response, db: DB, owner: Owner, request: Request, background: BackgroundTasks,
             revision: Annotated[str | None, Header(alias='If-Match')] = None):
        if batch.accountId != owner:
            raise AccountError(403, 'SYNC_ACCOUNT_MISMATCH', 'Пакет относится к другому аккаунту.')
        if revision is None:
            raise AccountError(428, 'SYNC_REVISION_REQUIRED', 'Сначала получите снимок синхронизации.')
        _, current_revision = snapshot(db, owner)
        if revision != current_revision:
            raise AccountError(412, 'SYNC_STALE', 'Получите свежий снимок перед повтором.')
        if len({(change.entity, change.id) for change in batch.changes}) != len(batch.changes):
            raise AccountError(422, 'VALIDATION_ERROR', 'Передайте одну операцию на запись.')
        for change in batch.changes:
            apply(db, owner, change)
            if change.operation == 'create':
                if change.entity == 'tasks':
                    enqueue_schedule(background, owner, request.state.request_id, task_id=change.id)
                elif change.entity == 'goals':
                    enqueue_schedule(background, owner, request.state.request_id, goal_id=change.id)
        records, revision = snapshot(db, owner)
        response.headers['ETag'] = revision
        return {'accountId': owner, 'records': records, 'revision': revision}

