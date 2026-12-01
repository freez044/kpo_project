"""PostgreSQL-backed API for the core planner."""
from dataclasses import asdict
from datetime import date, datetime, time, timedelta, timezone
from typing import Annotated, Literal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from fastapi import APIRouter, BackgroundTasks, Depends, Header, Query, Request, Response, UploadFile
from fastapi.encoders import jsonable_encoder
from fastapi.responses import JSONResponse
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import AwareDatetime, BaseModel, ConfigDict, EmailStr, Field, StringConstraints, ValidationError, field_validator, model_validator
from pydantic.alias_generators import to_camel
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.accounts import AccountError, Credentials, unauthorized
from app.ai_assistant import (AssistantService, CommandInput, DecisionInput, DecomposeInput,
                              proposal_history, proposal_row, public_proposal)
from app.ai_scheduling import ApplyProposal, ScheduleRequest, ScheduleService
from app.routers.files import attach, cleanup_files, download, export_account
from app.request_logging import logger
from app.routers.sync import install_sync_routes, lock_planner
from app.db.errors import NotFoundError, guarded_write
from app.db.repositories.categories import CategoryRepository
from app.db.repositories.goals import GoalRepository
from app.db.repositories.tasks import TaskFilters, TaskRepository
from app.db.repositories.users import UserRepository
from app.enums.priority import TaskPriority
from app.enums.statuses import GoalStatus, TaskStatus

Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
Description = Annotated[str, StringConstraints(max_length=10_000)]
Duration = Annotated[int, Field(gt=0, le=2_147_483_647)]
Color = Annotated[str, StringConstraints(pattern=r'^#[0-9a-fA-F]{6}$')]
WorkdayTime = Annotated[str, StringConstraints(pattern=r'^(?:[01][0-9]|2[0-3]):[0-5][0-9]$')]


class Input(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, extra='forbid')


class Patch(Input):
    @model_validator(mode='after')
    def validate_nulls(self):
        for name in self.model_fields_set:
            nullable = {'deadline', 'goal_id', 'category_id', 'duration_minutes',
                        'sort_order', 'color', 'study_group'}
            if isinstance(self, EventChanges):
                nullable.add('description')
            if name not in nullable and getattr(self, name) is None:
                raise ValueError(f'{to_camel(name)} cannot be null')
        return self


class GoalChanges(Patch):
    title: Title | None = None
    description: Description | None = None
    status: GoalStatus | None = None
    deadline: AwareDatetime | None = None
    category_id: UUID | None = None
    duration_minutes: Duration | None = None


class GoalCreate(GoalChanges):
    title: Title


class TaskChanges(Patch):
    title: Title | None = None
    description: Description | None = None
    status: TaskStatus | None = None
    priority: TaskPriority | None = None
    deadline: AwareDatetime | None = None
    goal_id: UUID | None = None
    category_id: UUID | None = None
    duration_minutes: Duration | None = None
    sort_order: Annotated[int, Field(ge=0, le=2_147_483_647)] | None = None


class TaskCreate(TaskChanges):
    title: Title


class CategoryChanges(Patch):
    name: Name | None = None
    color: Color | None = None


class CategoryCreate(CategoryChanges):
    name: Name


class NoteChanges(Patch):
    title: Title | None = None
    body: Description | None = None


class NoteCreate(NoteChanges):
    title: Title


class Timing(Patch):
    title: Title | None = None
    start_at: AwareDatetime | None = None
    end_at: AwareDatetime | None = None


class EventChanges(Timing):
    description: Description | None = None


class EventCreate(EventChanges):
    title: Title
    start_at: AwareDatetime
    end_at: AwareDatetime


class IntervalChanges(Timing):
    task_id: UUID | None = None


class IntervalCreate(IntervalChanges):
    task_id: UUID
    title: Title
    start_at: AwareDatetime
    end_at: AwareDatetime


class ProfileChanges(Patch):
    first_name: Name | None = None
    last_name: Name | None = None
    study_group: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)] | None = None
    timezone: Annotated[str, StringConstraints(max_length=64)] | None = None
    ai_history_enabled: bool | None = None
    workday_start: WorkdayTime | None = None
    workday_end: WorkdayTime | None = None

    @model_validator(mode='after')
    def valid_timezone(self):
        if self.timezone:
            try:
                ZoneInfo(self.timezone)
            except (KeyError, ValueError) as exc:
                raise ValueError('Неизвестный часовой пояс') from exc
        return self


class PasswordConfirmation(Input):
    password: Annotated[str, StringConstraints(min_length=8, max_length=128)]


class PasswordChange(PasswordConfirmation):
    new_password: Annotated[str, StringConstraints(min_length=8, max_length=128)]


class EmailChange(PasswordConfirmation):
    email: EmailStr = Field(max_length=254)
    normalize_email = field_validator('email', mode='before')(Credentials.normalize_email.__func__)


TASK_FIELDS = ('id', 'title', 'description', 'status', 'priority', 'deadline', 'goal_id',
               'category_id', 'duration_minutes', 'sort_order', 'source', 'completed_at',
               'created_at', 'updated_at')
GOAL_FIELDS = ('id', 'title', 'description', 'status', 'deadline', 'category_id',
               'duration_minutes', 'created_at', 'updated_at')


def fields(model, names):
    return {to_camel(name): getattr(model, name) for name in names}


def task_json(task):
    result = fields(task, TASK_FIELDS)
    now = datetime.now(timezone.utc)
    result['isOverdue'] = bool(task.deadline and task.deadline < now
                               and task.status not in (TaskStatus.DONE, TaskStatus.CANCELLED))
    if task.orioks_metadata:
        metadata = dict(task.orioks_metadata)
        if (datetime.fromisoformat(metadata['noPenaltyUntil']) if metadata.get('noPenaltyUntil') else None) != task.deadline:
            metadata.update(deadlineSource='MANUAL', noPenaltyUntil=task.deadline, reason=None)
        planned = datetime.fromisoformat(metadata['plannedDueAt']) if metadata.get('plannedDueAt') else None
        if task.status in (TaskStatus.DONE, TaskStatus.CANCELLED):
            metadata['stage'] = 'FINISHED'
        elif result['isOverdue']:
            metadata['stage'] = 'PENALTY'
        elif planned and task.deadline and planned < now:
            metadata['stage'] = 'GRACE'
        else:
            metadata['stage'] = 'BEFORE_FIRST' if planned else 'UNKNOWN'
        result['orioks'] = metadata
    return result


def row_json(row):
    return {to_camel(name): value for name, value in row.items() if name != 'user_id'}


# Only source-code constants and validated schema fields are used as identifiers.
def write_record(db, table, owner, values, record_id=None):
    if record_id is None:
        columns = ', '.join(['user_id', *values])
        binds = ', '.join(':' + key for key in ['owner', *values])
        statement = f'INSERT INTO planner.{table} ({columns}) VALUES ({binds}) RETURNING *'
    elif values:
        assignments = ', '.join(f'{key}=:{key}' for key in values)
        if table == 'notes':
            assignments += ', updated_at=now()'
        statement = f'UPDATE planner.{table} SET {assignments} WHERE user_id=:owner AND id=:id RETURNING *'
    else:
        statement = f'SELECT * FROM planner.{table} WHERE user_id=:owner AND id=:id'
    with guarded_write(db):
        row = db.execute(text(statement), dict(owner=owner, id=record_id, **values)).mappings().one_or_none()
    if row is None:
        raise NotFoundError('Запись не найдена')
    return row_json(row)


def delete_record(db, table, owner, record_id):
    result = db.execute(text(f'DELETE FROM planner.{table} WHERE user_id=:owner AND id=:id'),
                        dict(owner=owner, id=record_id))
    if not result.rowcount:
        raise NotFoundError('Запись не найдена')
    return Response(status_code=204)


def calendar_data(db, owner, start, end):
    if end <= start or end - start > timedelta(days=366):
        raise AccountError(422, 'VALIDATION_ERROR', 'Укажите период длиной до 366 дней.')
    data = {}
    parameters = dict(owner=owner, start=start, end=end)
    for key, table in [('events', 'calendar_events'), ('scheduleItems', 'schedule_items'),
                       ('lessons', 'academic_lessons')]:
        rows = db.execute(text(f"""
            SELECT * FROM planner.{table} WHERE user_id=:owner
              AND start_at<:end AND end_at>:start ORDER BY start_at, id
        """), parameters).mappings()
        data[key] = [row_json(row) for row in rows]
    rows = db.execute(text('SELECT * FROM planner.calendar_overlaps(:owner, :start, :end)'),
                      parameters).mappings()
    data['overlaps'] = [row_json(row) for row in rows]
    return data


def file_metadata(db, owner, task=None, goal=None):
    rows = db.execute(text("""
        SELECT id, task_id, goal_id, original_name, mime_type, size_bytes, created_at
        FROM planner.file_attachments WHERE user_id=:owner AND
        (task_id=:task OR goal_id=:goal) ORDER BY created_at, id
    """), dict(owner=owner, task=task, goal=goal)).mappings()
    return [row_json(row) for row in rows]


def create_planner_router(accounts, ai_client):
    scheduling = ScheduleService(accounts.engine, ai_client)
    assistant = AssistantService(accounts.engine, ai_client, scheduling)
    router = APIRouter(prefix='/api/v1')
    bearer = HTTPBearer(auto_error=False)

    def identity(credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)]):
        if credentials is None:
            raise unauthorized()
        return accounts.claims(credentials.credentials)

    def transaction():
        with Session(accounts.engine, expire_on_commit=False) as db:
            try:
                with db.begin():
                    yield db
            except Exception:
                for path in db.info.get('uploaded_paths', ()):
                    try:
                        path.unlink(missing_ok=True)
                    except OSError:
                        logger.error('attachment rollback cleanup failed')
                raise

    # These aliases are local so FastAPI captures this app's engine and signing key.
    DB = Annotated[Session, Depends(transaction, scope='function')]
    Identity = Annotated[tuple[UUID, UUID], Depends(identity)]

    def verified_account(db, credentials):
        owner, session_id = credentials
        alive = db.execute(text("""
            SELECT 1 FROM planner.sessions WHERE id=:id AND user_id=:owner
            AND revoked_at IS NULL AND expires_at>now()
        """), dict(id=session_id, owner=owner)).scalar()
        if alive is None:
            raise unauthorized()
        return owner

    def current_owner(request: Request, db: DB, credentials: Identity):
        owner = verified_account(db, credentials)
        if request.method in {'POST', 'PATCH', 'DELETE', 'PUT'}:
            lock_planner(db, owner)
        return owner

    Owner = Annotated[UUID, Depends(current_owner)]

    @router.get('/tasks', tags=['Задачи'])
    def tasks(db: DB, owner: Owner, status: TaskStatus | None = None,
              priority: TaskPriority | None = None, overdue: bool | None = None,
              goal_id: Annotated[UUID | None, Query(alias='goalId')] = None,
              category_id: Annotated[UUID | None, Query(alias='categoryId')] = None):
        filters = TaskFilters(status=status, priority=priority, goal_id=goal_id,
                              category_id=category_id, overdue=overdue)
        return [task_json(task) for task in TaskRepository(db).list(owner, filters)]

    @router.post('/tasks', status_code=201, tags=['Задачи'])
    def create_task(data: TaskCreate, db: DB, owner: Owner, request: Request, background: BackgroundTasks):
        task = TaskRepository(db).create(owner, data.model_dump(exclude_unset=True))
        scheduling.enqueue(background, owner, request.state.request_id, task_id=task.id)
        return task_json(task)

    @router.get('/tasks/{task_id}', tags=['Задачи'])
    def task(task_id: UUID, db: DB, owner: Owner):
        item = TaskRepository(db).get(owner, task_id)
        return dict(task_json(item), files=file_metadata(db, owner, item.id, item.goal_id))

    @router.patch('/tasks/{task_id}', tags=['Задачи'])
    def change_task(task_id: UUID, data: TaskChanges, db: DB, owner: Owner):
        return task_json(TaskRepository(db).update(owner, task_id, data.model_dump(exclude_unset=True)))

    @router.delete('/tasks/{task_id}', status_code=204, tags=['Задачи'])
    def remove_task(task_id: UUID, db: DB, owner: Owner, background: BackgroundTasks):
        TaskRepository(db).delete(owner, task_id)
        background.add_task(cleanup_files, accounts.engine, accounts.settings.attachment_path)
        return Response(status_code=204)

    @router.get('/tasks/{task_id}/deletion-preview', tags=['Задачи'])
    def task_preview(task_id: UUID, db: DB, owner: Owner):
        return row_json(asdict(TaskRepository(db).deletion_preview(owner, task_id)))

    @router.get('/goals', tags=['Цели'])
    def goals(db: DB, owner: Owner, status: GoalStatus | None = None):
        return [fields(goal, GOAL_FIELDS) for goal in GoalRepository(db).list(owner, status)]

    @router.post('/goals', status_code=201, tags=['Цели'])
    def create_goal(data: GoalCreate, db: DB, owner: Owner, request: Request, background: BackgroundTasks):
        goal = GoalRepository(db).create(owner, data.model_dump(exclude_unset=True))
        scheduling.enqueue(background, owner, request.state.request_id, goal_id=goal.id)
        return fields(goal, GOAL_FIELDS)

    @router.get('/goals/{goal_id}', tags=['Цели'])
    def goal(goal_id: UUID, db: DB, owner: Owner):
        repo = GoalRepository(db)
        result = fields(repo.get(owner, goal_id), GOAL_FIELDS)
        return dict(result, progress=asdict(repo.progress(owner, goal_id)),
                    tasks=[task_json(item) for item in TaskRepository(db).list(owner, TaskFilters(goal_id=goal_id))],
                    files=file_metadata(db, owner, goal=goal_id))

    @router.patch('/goals/{goal_id}', tags=['Цели'])
    def change_goal(goal_id: UUID, data: GoalChanges, db: DB, owner: Owner):
        value = GoalRepository(db).update(owner, goal_id, data.model_dump(exclude_unset=True))
        return fields(value, GOAL_FIELDS)

    @router.delete('/goals/{goal_id}', status_code=204, tags=['Цели'])
    def remove_goal(goal_id: UUID, db: DB, owner: Owner, background: BackgroundTasks):
        GoalRepository(db).delete(owner, goal_id)
        background.add_task(cleanup_files, accounts.engine, accounts.settings.attachment_path)
        return Response(status_code=204)

    @router.get('/goals/{goal_id}/deletion-preview', tags=['Цели'])
    def goal_preview(goal_id: UUID, db: DB, owner: Owner):
        preview = GoalRepository(db).deletion_preview(owner, goal_id)
        return dict(tasksDetached=preview.tasks, files=preview.files)

    @router.get('/categories', tags=['Категории'])
    def categories(db: DB, owner: Owner):
        return [fields(item, ('id', 'name', 'color')) for item in CategoryRepository(db).list(owner)]

    @router.post('/categories', status_code=201, tags=['Категории'])
    def create_category(data: CategoryCreate, db: DB, owner: Owner):
        item = CategoryRepository(db).create(owner, data.model_dump(exclude_unset=True))
        return fields(item, ('id', 'name', 'color'))

    @router.patch('/categories/{category_id}', tags=['Категории'])
    def change_category(category_id: UUID, data: CategoryChanges, db: DB, owner: Owner):
        item = CategoryRepository(db).update(owner, category_id, data.model_dump(exclude_unset=True))
        return fields(item, ('id', 'name', 'color'))

    @router.delete('/categories/{category_id}', status_code=204, tags=['Категории'])
    def remove_category(category_id: UUID, db: DB, owner: Owner):
        CategoryRepository(db).delete(owner, category_id)
        return Response(status_code=204)

    @router.get('/notes', tags=['Заметки'])
    def notes(db: DB, owner: Owner):
        rows = db.execute(text('SELECT * FROM planner.notes WHERE user_id=:owner ORDER BY updated_at DESC, id'),
                          dict(owner=owner)).mappings()
        return [row_json(row) for row in rows]

    @router.post('/notes', status_code=201, tags=['Заметки'])
    def create_note(data: NoteCreate, db: DB, owner: Owner):
        return write_record(db, 'notes', owner, data.model_dump(exclude_unset=True))

    @router.get('/notes/{note_id}', tags=['Заметки'])
    def note(note_id: UUID, db: DB, owner: Owner):
        return write_record(db, 'notes', owner, {}, note_id)

    @router.patch('/notes/{note_id}', tags=['Заметки'])
    def change_note(note_id: UUID, data: NoteChanges, db: DB, owner: Owner):
        return write_record(db, 'notes', owner, data.model_dump(exclude_unset=True), note_id)

    @router.delete('/notes/{note_id}', status_code=204, tags=['Заметки'])
    def remove_note(note_id: UUID, db: DB, owner: Owner):
        return delete_record(db, 'notes', owner, note_id)

    @router.get('/calendar', tags=['Календарь'])
    def calendar(db: DB, owner: Owner, start: Annotated[AwareDatetime, Query(alias='from')],
                 end: Annotated[AwareDatetime, Query(alias='to')]):
        return calendar_data(db, owner, start, end)

    @router.post('/calendar-events', status_code=201, tags=['Календарь'])
    def create_event(data: EventCreate, db: DB, owner: Owner):
        return write_record(db, 'calendar_events', owner, data.model_dump(exclude_unset=True))

    @router.patch('/calendar-events/{event_id}', tags=['Календарь'])
    def change_event(event_id: UUID, data: EventChanges, db: DB, owner: Owner):
        return write_record(db, 'calendar_events', owner, data.model_dump(exclude_unset=True), event_id)

    @router.delete('/calendar-events/{event_id}', status_code=204, tags=['Календарь'])
    def remove_event(event_id: UUID, db: DB, owner: Owner):
        return delete_record(db, 'calendar_events', owner, event_id)

    @router.post('/schedule-items', status_code=201, tags=['Календарь'])
    def create_interval(data: IntervalCreate, db: DB, owner: Owner):
        item = write_record(db, 'schedule_items', owner, data.model_dump(exclude_unset=True))
        conflicts = calendar_data(db, owner, item['startAt'], item['endAt'])['overlaps']
        return dict(item, overlaps=[pair for pair in conflicts if item['id'] in (pair['firstId'], pair['secondId'])])

    @router.patch('/schedule-items/{item_id}', tags=['Календарь'])
    def change_interval(item_id: UUID, data: IntervalChanges, db: DB, owner: Owner):
        return write_record(db, 'schedule_items', owner, data.model_dump(exclude_unset=True), item_id)

    @router.delete('/schedule-items/{item_id}', status_code=204, tags=['Календарь'])
    def remove_interval(item_id: UUID, db: DB, owner: Owner):
        return delete_record(db, 'schedule_items', owner, item_id)

    @router.patch('/me', tags=['Аккаунты'])
    def change_profile(data: ProfileChanges, db: DB, owner: Owner):
        repository = UserRepository(db)
        changes = data.model_dump(exclude_unset=True)
        if 'workday_start' in changes or 'workday_end' in changes:
            current = repository.get(owner)
            for field in ('workday_start', 'workday_end'):
                if field in changes:
                    changes[field] = time.fromisoformat(changes[field])
            if changes.get('workday_start', current.workday_start) >= changes.get('workday_end', current.workday_end):
                raise AccountError(422, 'AI_INVALID_WORKDAY', 'Конец рабочего дня должен быть позже его начала.')
        return accounts.public(repository.update(owner, changes))

    def confirm_password(db, owner, password):
        user = db.execute(text('SELECT password_hash FROM planner.users WHERE id=:id FOR UPDATE'),
                          dict(id=owner)).scalar_one_or_none()
        if user is None or not accounts.verify(password, user):
            raise AccountError(401, 'INVALID_CREDENTIALS', 'Неверный пароль.')

    @router.post('/me/password', status_code=204, tags=['Аккаунты'])
    def change_password(data: PasswordChange, db: DB, owner: Owner, claims: Identity):
        confirm_password(db, owner, data.password)
        UserRepository(db).update(owner, dict(password_hash=accounts.hasher.hash(data.new_password)))
        db.execute(text('CALL planner.revoke_user_sessions(:owner, :keep)'),
                   dict(owner=owner, keep=claims[1]))
        return Response(status_code=204)

    @router.post('/me/email', tags=['Аккаунты'])
    def change_email(data: EmailChange, db: DB, owner: Owner):
        confirm_password(db, owner, data.password)
        return accounts.public(UserRepository(db).update(owner, {'email': str(data.email)}))

    @router.delete('/me', status_code=204, tags=['Аккаунты'])
    def remove_account(data: PasswordConfirmation, db: DB, owner: Owner, background: BackgroundTasks):
        confirm_password(db, owner, data.password)
        UserRepository(db).delete(owner)
        background.add_task(cleanup_files, accounts.engine, accounts.settings.attachment_path)
        response = Response(status_code=204)
        response.delete_cookie('refresh_token', path='/api/v1/auth', httponly=True,
                               secure=accounts.settings.cookie_secure, samesite='strict')
        return response

    @router.get('/me/export', tags=['Аккаунты'])
    def export(db: DB, owner: Owner):
        lock_planner(db, owner)
        profile = accounts.public(UserRepository(db).get(owner))
        return export_account(db, accounts.settings.attachment_path, owner, profile)

    @router.get('/tasks/{task_id}/files', tags=['Файлы'])
    def list_task_files(task_id: UUID, db: DB, owner: Owner):
        item = TaskRepository(db).get(owner, task_id)
        return file_metadata(db, owner, item.id, item.goal_id)

    @router.post('/tasks/{task_id}/files', status_code=201, tags=['Файлы'])
    def attach_to_task(task_id: UUID, file: UploadFile, db: DB, owner: Owner):
        return row_json(attach(db, accounts.settings.attachment_path, owner, task_id, 'task', file))

    @router.post('/goals/{goal_id}/files', status_code=201, tags=['Файлы'])
    def attach_to_goal(goal_id: UUID, file: UploadFile, db: DB, owner: Owner):
        return row_json(attach(db, accounts.settings.attachment_path, owner, goal_id, 'goal', file))

    @router.get('/files/{file_id}', tags=['Файлы'])
    def download_file(file_id: UUID, db: DB, owner: Owner):
        return download(db, accounts.settings.attachment_path, owner, file_id)

    @router.delete('/files/{file_id}', status_code=204, tags=['Файлы'])
    def remove_file(file_id: UUID, db: DB, owner: Owner, background: BackgroundTasks):
        response = delete_record(db, 'file_attachments', owner, file_id)
        background.add_task(cleanup_files, accounts.engine, accounts.settings.attachment_path)
        return response

    @router.get('/offline-snapshot', tags=['Календарь'])
    def snapshot(db: DB, owner: Owner, days: Annotated[int, Query(ge=1, le=358)] = 28):
        zone = UserRepository(db).get(owner).timezone
        lock_planner(db, owner)
        now = datetime.now(ZoneInfo(zone))
        start = datetime.combine(now.date() - timedelta(days=7), time.min, now.tzinfo)
        end = datetime.combine(now.date() + timedelta(days=days + 1), time.min, now.tzinfo)
        return dict(accountId=owner, timezone=zone, generatedAt=now, calendarFrom=start.date(),
                    calendarUntil=(end - timedelta(days=1)).date(), categories=categories(db, owner),
                    tasks=tasks(db, owner), calendar=calendar_data(db, owner, start, end))

    @router.get('/assignments', tags=['Календарь'])
    def assignments(db: DB, owner: Owner):
        rows = db.execute(text("""
            SELECT a.* FROM planner.academic_assignments AS a WHERE a.user_id=:owner AND NOT a.is_done
              AND NOT EXISTS (
                  SELECT 1 FROM planner.tasks AS t WHERE t.user_id=a.user_id
                  AND t.orioks_event_key=a.external_id AND t.status='DONE'
              )
            ORDER BY a.deadline NULLS LAST, a.id
        """), dict(owner=owner)).mappings()
        return [row_json(row) for row in rows]

    @router.get('/workload', tags=['Календарь'])
    def workload(db: DB, owner: Owner, start: Annotated[date | None, Query(alias='from')] = None,
                 weeks: Annotated[int, Query(ge=1, le=12)] = 4):
        zone = ZoneInfo(UserRepository(db).get(owner).timezone)
        if start is None:
            start = datetime.now(zone).date()
        rows = db.execute(text('SELECT * FROM planner.workload_by_week(:owner, :start, :weeks)'),
                          dict(owner=owner, start=start, weeks=weeks)).mappings().all()
        overdue_tasks = db.scalar(text("""
            SELECT count(*) FROM planner.tasks WHERE user_id=:owner AND planner.task_is_overdue(deadline, status)
        """), {'owner': owner})
        deadlines = [item['deadline'] for item in assignments(db, owner) if item['deadline']]
        civil_dates = [deadline.astimezone(zone).date() for deadline in deadlines]
        now = datetime.now(timezone.utc)
        return {'weeks': [row_json(row) | {'assignmentsDue': sum(row['week_start'] <= day < row['week_start'] + timedelta(days=7)
                                                               for day in civil_dates)} for row in rows],
                'overdueTasks': overdue_tasks, 'overdueAssignments': sum(deadline < now for deadline in deadlines)}

    @router.get('/dashboard', tags=['Задачи'])
    def dashboard(db: DB, owner: Owner):
        zone = ZoneInfo(UserRepository(db).get(owner).timezone)
        now = datetime.now(zone)
        start = datetime.combine(now.date(), time.min, zone)
        end = start + timedelta(days=1)
        upcoming_end = start + timedelta(days=7)
        all_tasks = [task_json(task) for task in TaskRepository(db).list(owner)]
        return dict(
            date=now.date(),
            completedCount=sum(item['status'] == TaskStatus.DONE for item in all_tasks),
            today=[item for item in all_tasks if item['deadline'] and start <= item['deadline'] < end],
            overdue=[item for item in all_tasks if item['isOverdue']],
            upcoming=[item for item in all_tasks if item['deadline'] and end <= item['deadline'] < upcoming_end
                      and item['status'] not in (TaskStatus.DONE, TaskStatus.CANCELLED)],
            assignments=assignments(db, owner),
        )

    @router.post('/ai/schedule-proposals', status_code=201, tags=['ИИ'])
    def generate_schedule(data: ScheduleRequest, request: Request, credentials: Identity,
                          key: Annotated[str | None, Header(alias='Idempotency-Key', min_length=1,
                                                             max_length=128, pattern=r'^[A-Za-z0-9._:-]+$')] = None):
        with Session(accounts.engine) as db:
            owner = verified_account(db, credentials)
        return scheduling.generate(owner, data, 'user:' + (key or uuid4().hex), request.state.request_id)

    @router.post('/ai/command', status_code=201, tags=['ИИ'])
    def command(data: CommandInput, request: Request, credentials: Identity):
        with Session(accounts.engine) as db:
            owner = verified_account(db, credentials)
        return assistant.generate(owner, request.state.request_id, prompt=data.text)

    @router.post('/ai/decompose', status_code=201, tags=['ИИ'])
    def decompose(data: DecomposeInput, request: Request, credentials: Identity):
        with Session(accounts.engine) as db:
            owner = verified_account(db, credentials)
        return assistant.generate(owner, request.state.request_id, goal_id=data.goalId)

    @router.get('/ai/proposals', tags=['ИИ'])
    def proposals(db: DB, owner: Owner, limit: Annotated[int, Query(ge=1, le=100)] = 50,
                  offset: Annotated[int, Query(ge=0)] = 0, kind: Literal['SCHEDULE', 'COMMAND', 'DECOMPOSE'] | None = None):
        return proposal_history(db, owner, kind, limit, offset)

    @router.get('/ai/proposals/export', tags=['ИИ'])
    def export_ai_history(db: DB, owner: Owner):
        return JSONResponse(jsonable_encoder({'schemaVersion': 1, 'proposals': proposal_history(db, owner, export=True)}),
                            headers={'Content-Disposition': 'attachment; filename="ai-history.json"'})

    @router.get('/ai/proposals/{proposal_id}', tags=['ИИ'])
    def proposal(proposal_id: UUID, db: DB, owner: Owner):
        return public_proposal(proposal_row(db, owner, proposal_id))

    @router.post('/ai/proposals/{proposal_id}/apply', tags=['ИИ'])
    def apply_proposal(proposal_id: UUID, db: DB, owner: Owner, data: DecisionInput | None = None):
        row = proposal_row(db, owner, proposal_id, lock=True)
        if row.kind == 'SCHEDULE':
            try:
                schedule_data = ApplyProposal.model_validate(data.model_dump()) if data else None
            except ValidationError:
                raise AccountError(422, 'VALIDATION_ERROR', 'Проверьте интервалы предложения.') from None
            return scheduling.apply(db, owner, proposal_id, schedule_data)
        return assistant.apply(db, owner, row, data.finalData if data else None)

    @router.post('/ai/proposals/{proposal_id}/reject', tags=['ИИ'])
    def reject_proposal(proposal_id: UUID, db: DB, owner: Owner):
        row = proposal_row(db, owner, proposal_id, lock=True)
        if row.kind == 'SCHEDULE':
            return scheduling.reject(db, owner, proposal_id)
        return assistant.reject(db, owner, row)

    install_sync_routes(router, DB, Owner, scheduling.enqueue)
    return router

