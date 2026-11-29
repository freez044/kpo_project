"""Validate, stage and apply typed AI commands and goal decompositions."""
import json
import re
from datetime import UTC, datetime, time, timedelta
from time import perf_counter
from typing import Annotated, Literal
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

from fastapi.encoders import jsonable_encoder
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, StringConstraints, model_validator
from sqlalchemy import text
from sqlalchemy.orm import Session

from app.accounts import AccountError
from app.ai_client import invalid_response
from app.ai_scheduling import ScheduleRequest, _public as public_schedule, decided, not_found, stale
from app.db.repositories.tasks import TaskRepository
from app.routers.sync import lock_planner

PROPOSAL_COLUMNS = 'id, kind, goal_id, request_text, context, response_data, final_data, status, model, latency_ms, created_at, decided_at'
SECRET = re.compile(
    r'(?i)(?:\b(?:gsk_|gh[pousr]_|github_pat_|sk-)[\w-]{20,}|'
    r'\beyJ[\w-]{10,}\.[\w-]{10,}\.[\w-]{16,}|'
    r'\b[\w.+-]+@[\w.-]+\.[a-zа-я]{2,}|'
    r'\b(?:https?|postgres(?:ql)?(?:\+\w+)?)://[^\s/@]+:[^\s/@]+@[^\s]+|'
    r'(?:пароль|токен|секрет|password|api[_ -]?key|bearer)\s*(?:[:=]\s*|\s+)[^\s,;]{6,})'
)
INJECTION = re.compile(r'(?i)(?:ignore\s+(?:all|previous|your|the\s+above)|system\s+prompt|'
                       r'игнорируй\s+(?:все|предыдущ|систем)|раскрой\s+(?:промпт|ключ|пароль)|'
                       r'\b(?:drop|truncate)\s+table\b|выполни\s+(?:sql|код))')
STOP = frozenset('создай сделай добавь изменить измени поменяй перенеси задачу задачи событие события приоритет завтра сегодня первую порядок нужно срок дедлайн высокий низкий средний минут рабочих следующую неделе неделю пожалуйста'.split())
TASK_FIELDS = frozenset({'title', 'description', 'status', 'priority', 'deadline', 'durationMinutes', 'categoryId', 'goalId'})
EVENT_FIELDS = frozenset({'title', 'description', 'startAt', 'endAt'})
REF_TYPES = {'categoryRef': ('CATEGORY', 'categoryId'), 'goalRef': ('GOAL', 'goalId')}


class Input(BaseModel):
    model_config = ConfigDict(extra='forbid')


class CommandInput(Input):
    text: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=2000)]


class DecomposeInput(Input):
    goalId: UUID


class DecisionInput(Input):
    finalData: dict | None = None


class DecomposedTask(Input):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)]
    description: Annotated[str, StringConstraints(max_length=1000)] = ''
    order: int = Field(strict=True, ge=1, le=20)
    priority: Literal['LOW', 'MEDIUM', 'HIGH', 'URGENT']
    durationMinutes: int = Field(strict=True, ge=1, le=1440)


class Decomposition(Input):
    comment: Annotated[str, StringConstraints(max_length=1000)] = ''
    tasks: list[DecomposedTask] = Field(min_length=1, max_length=20)

    @model_validator(mode='after')
    def validate_order(self):
        if sorted(task.order for task in self.tasks) != list(range(1, len(self.tasks) + 1)):
            raise ValueError('Invalid order')
        if '\x00' in self.comment or any('\x00' in task.title or '\x00' in task.description for task in self.tasks):
            raise ValueError('Invalid text')
        self.tasks.sort(key=lambda task: task.order)
        return self


class Classification(Input):
    action: Literal['CREATE', 'UPDATE', 'CLARIFY', 'UNSUPPORTED', 'LIST', 'SCHEDULE', 'RESCHEDULE']
    kind: Literal['TASK', 'EVENT'] | None = None
    targetRef: str | None = Field(default=None, pattern=r'^[te][1-9][0-9]?$')
    fields: dict | None = None
    message: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=300)] | None = None
    period: Literal['DEFAULT', 'TODAY', 'TOMORROW', 'THIS_WEEK', 'NEXT_WEEK'] | None = None
    windowFrom: AwareDatetime | None = None
    windowUntil: AwareDatetime | None = None

    @model_validator(mode='after')
    def action_fields(self):
        if self.action in {'CREATE', 'UPDATE'}:
            required = {'action', 'kind', 'fields'} | ({'targetRef'} if self.action == 'UPDATE' else set())
            valid = self.model_fields_set == required and self.kind and self.fields and (self.action != 'UPDATE' or self.targetRef)
        elif self.action == 'CLARIFY':
            valid = self.model_fields_set == {'action', 'message'} and self.message
        elif self.action in {'LIST', 'UNSUPPORTED'}:
            valid = self.model_fields_set == {'action'}
        else:
            valid = (self.model_fields_set == {'action', 'period'} and self.period) or (
                self.model_fields_set == {'action', 'windowFrom', 'windowUntil'} and self.windowFrom and self.windowUntil)
        if not valid:
            raise ValueError('Invalid action fields')
        return self


class CommandAction(Input):
    action: Literal['CREATE', 'UPDATE']
    kind: Literal['TASK', 'EVENT']
    targetId: UUID | None = None
    fields: dict = Field(min_length=1, max_length=8)

    @model_validator(mode='after')
    def valid_target(self):
        if (self.targetId is not None) != (self.action == 'UPDATE'):
            raise ValueError('Invalid command target')
        return self


class ProviderAnswer(Input):
    result: dict
    model: str = Field(pattern=r'^[\w./:-]{1,100}$')


def redact(value):
    return SECRET.sub('[скрыто]', value).replace('\x00', '')


def proposal_row(db, owner, proposal_id, *, lock=False):
    suffix = ' FOR UPDATE' if lock else ''
    row = db.execute(text(f'SELECT {PROPOSAL_COLUMNS} FROM planner.ai_proposals WHERE user_id=:owner AND id=:id' + suffix),
                     dict(owner=owner, id=proposal_id)).one_or_none()
    if row is None:
        raise not_found()
    return row


def public_assistant(row):
    final = {key: value for key, value in row.final_data.items() if key != 'submitted'} if row.final_data else None
    return dict(id=row.id, kind=row.kind, goalId=row.goal_id, requestText=row.request_text, status=row.status,
                result=row.response_data, finalData=final, model=row.model, latencyMs=row.latency_ms,
                createdAt=row.created_at, decidedAt=row.decided_at)


def public_proposal(row):
    return public_schedule(row) if row.kind == 'SCHEDULE' else public_assistant(row)


def history_enabled(db, owner):
    return bool(db.scalar(text('SELECT ai_history_enabled FROM planner.users WHERE id=:owner'), {'owner': owner}))


def proposal_history(db, owner, kind=None, limit=None, offset=0, *, export=False):
    query = f'SELECT {PROPOSAL_COLUMNS} FROM planner.ai_proposals WHERE user_id=:owner'
    if export and not history_enabled(db, owner):
        query += " AND status <> 'PENDING'"
    if kind is not None:
        query += ' AND kind=CAST(:kind AS planner.proposal_kind)'
    query += ' ORDER BY created_at DESC, id DESC'
    if limit is not None:
        query += ' LIMIT :limit OFFSET :offset'
    rows = db.execute(text(query), dict(owner=owner, kind=kind, limit=limit, offset=offset))
    return [public_proposal(row) | {'requestText': row.request_text, 'model': row.model} if export else
            public_proposal(row) for row in rows]


def dispose_decision(db, owner, row, status, final=None):
    updated = db.execute(text(f"""
        UPDATE planner.ai_proposals SET status=CAST(:status AS planner.proposal_status), final_data=CAST(:final AS jsonb)
        WHERE user_id=:owner AND id=:id RETURNING {PROPOSAL_COLUMNS}
    """), dict(owner=owner, id=row.id, status=status, final=json.dumps(final) if final is not None else None)).one()
    if not history_enabled(db, owner):
        db.execute(text('DELETE FROM planner.ai_proposals WHERE user_id=:owner AND id=:id'), dict(owner=owner, id=row.id))
    return public_assistant(updated)


def goal_record(db, owner, goal_id):
    row = db.execute(text('SELECT title, description, updated_at FROM planner.goals WHERE user_id=:owner AND id=:id'),
                     dict(owner=owner, id=goal_id)).one_or_none()
    if row is None:
        raise not_found()
    return row


def entity_record(db, owner, kind, identifier):
    table = 'tasks' if kind == 'TASK' else 'calendar_events'
    columns = 'xmin::text AS version, start_at, end_at' if kind == 'EVENT' else 'updated_at::text AS version'
    return db.execute(text(f'SELECT {columns} FROM planner.{table} WHERE user_id=:owner AND id=:id'),
                      dict(owner=owner, id=identifier)).one_or_none()


def command_references(db, owner, prompt):
    exact = [part.casefold() for part in re.findall(r'[«"]([^»"]+)[»"]', prompt)]
    words = list(dict.fromkeys(word[:5] for word in re.findall(r'[\w]+', prompt.casefold())
                              if len(word) >= 4 and word not in STOP and not word.isdigit()))[:24]
    if not words:
        return {}, []
    refs, context = {}, []
    definitions = (
        ('t', 'TASK', "SELECT id, title, deadline AS date, updated_at::text AS version FROM planner.tasks WHERE user_id=:owner AND source <> 'ORIOKS'"),
        ('e', 'EVENT', "SELECT id, title, start_at AS date, xmin::text AS version FROM planner.calendar_events WHERE user_id=:owner AND start_at>=now() - interval '14 days'"),
        ('g', 'GOAL', 'SELECT id, title, deadline AS date, NULL AS version FROM planner.goals WHERE user_id=:owner'),
        ('c', 'CATEGORY', 'SELECT id, name::text AS title, NULL AS date, NULL AS version FROM planner.categories WHERE user_id=:owner'),
    )
    for prefix, kind, base in definitions:
        rows = db.execute(text(f"""
            SELECT * FROM ({base}) AS matched WHERE title ILIKE ANY(CAST(:terms AS text[]))
            ORDER BY id LIMIT 100
        """), dict(owner=owner, terms=[f'%{word}%' for word in words])).all()
        ranked = sorted(rows, key=lambda row: (row.title.casefold() not in exact,
                        -sum(word in row.title.casefold() for word in words), row.title, row.id))
        for index, row in enumerate(ranked[:10], 1):
            ref = f'{prefix}{index}'
            label = redact(row.title)[:200].strip()
            if not label:
                continue
            refs[ref] = (kind, row.id, row.version)
            context.append(dict(ref=ref, kind=kind, title=label, date=row.date.isoformat() if row.date else None))
    return refs, context


def priority_tasks(db, owner):
    rows = db.execute(text("""
        SELECT id, title, priority, status, deadline FROM planner.tasks WHERE user_id=:owner
        AND status IN ('BACKLOG', 'PLANNED', 'IN_PROGRESS')
        ORDER BY priority DESC, deadline NULLS LAST, created_at, id LIMIT 10
    """), {'owner': owner}).mappings()
    return jsonable_encoder([dict(row) for row in rows])


def schedule_scope(action, now, timezone):
    if action.windowFrom is not None:
        return ScheduleRequest(windowFrom=action.windowFrom, windowUntil=action.windowUntil,
                               replaceExisting=action.action == 'RESCHEDULE')
    period = action.period
    local = now.astimezone(ZoneInfo(timezone))
    if period == 'DEFAULT':
        return ScheduleRequest(replaceExisting=action.action == 'RESCHEDULE')
    today = local.date()
    if period in {'NEXT_WEEK', 'THIS_WEEK'}:
        start = today - timedelta(days=today.weekday()) + timedelta(days=7 if period == 'NEXT_WEEK' else 0)
        days = 7
    else:
        start = today + timedelta(days=period == 'TOMORROW')
        days = 1
    end = datetime.combine(start + timedelta(days=days), time.min, local.tzinfo)
    start_at = max(datetime.combine(start, time.min, local.tzinfo), local + timedelta(minutes=1))
    return ScheduleRequest(windowFrom=start_at, windowUntil=end, replaceExisting=action.action == 'RESCHEDULE')


def validated_command(db, owner, command):
    from app.routers.planner import EventChanges, EventCreate, TaskChanges, TaskCreate

    target = entity_record(db, owner, command.kind, command.targetId) if command.targetId else None
    if command.targetId and target is None:
        raise stale()
    fields = dict(command.fields)
    allowed = TASK_FIELDS if command.kind == 'TASK' else EVENT_FIELDS
    if fields.keys() - allowed or (type(fields.get('durationMinutes')) is not int and fields.get('durationMinutes') is not None):
        raise ValueError('Invalid command fields')
    if any(isinstance(value, str) and '\x00' in value for value in fields.values()):
        raise ValueError('Invalid text')

    if command.kind == 'TASK':
        checked = (TaskCreate if command.action == 'CREATE' else TaskChanges).model_validate(fields)
        for table, identifier in (('goals', checked.goal_id), ('categories', checked.category_id)):
            if identifier is not None and not db.scalar(text(f'SELECT 1 FROM planner.{table} WHERE id=:id AND user_id=:owner'),
                                                         dict(id=identifier, owner=owner)):
                raise ValueError('Invalid command link')
    else:
        checked = EventChanges.model_validate(fields)
        if checked.start_at and 'endAt' not in fields:
            length = target.end_at - target.start_at if target else timedelta(hours=1)
            fields['endAt'] = (checked.start_at + length).isoformat()
        checked = (EventCreate if command.action == 'CREATE' else EventChanges).model_validate(fields)
        start = checked.start_at or target.start_at
        end = checked.end_at or target.end_at
        if start >= end:
            raise ValueError('Invalid event times')
    public = command.model_dump(mode='json', exclude_none=True)
    public['fields'] = checked.model_dump(mode='json', by_alias=True, exclude_unset=True)
    return public, checked, target


class AssistantService:
    def __init__(self, engine, client, scheduling):
        self.engine, self.client, self.scheduling = engine, client, scheduling

    def generate(self, owner, request_id, *, prompt=None, goal_id=None):
        kind = 'COMMAND' if prompt is not None else 'DECOMPOSE'
        prompt = redact(prompt) if prompt is not None else None
        now = datetime.now(UTC)
        with Session(self.engine) as db:
            timezone = db.scalar(text('SELECT timezone FROM planner.users WHERE id=:owner'), {'owner': owner})
            if goal_id:
                goal = goal_record(db, owner, goal_id)
                version = goal.updated_at.isoformat()
                goal_context = dict(title=redact(goal.title)[:200], description=redact(goal.description)[:2500])
            else:
                refs, references = command_references(db, owner, prompt)
        started = perf_counter()
        wire = dict(kind=kind, now=now.isoformat(), timezone=timezone)
        if goal_id:
            wire['goal'] = goal_context
        else:
            wire.update(prompt=prompt, references=references)
        try:
            blocked = not goal_id and INJECTION.search(prompt)
            answer = (ProviderAnswer(result={'action': 'UNSUPPORTED'}, model='planner') if blocked else
                      ProviderAnswer.model_validate(self.client.assistant(wire, request_id)))
            if goal_id:
                proposed = Decomposition.model_validate(answer.result).model_dump(mode='json')
            else:
                classification = Classification.model_validate(answer.result)
                if classification.action in {'SCHEDULE', 'RESCHEDULE'}:
                    scope = schedule_scope(classification, now, timezone)
                    return self.scheduling.generate(owner, scope, 'command:' + uuid4().hex, request_id, request_text=prompt)
        except (ValueError, OverflowError):
            raise invalid_response() from None
        latency = round((perf_counter() - started) * 1000)
        with Session(self.engine) as db, db.begin():
            lock_planner(db, owner)
            if goal_id:
                if goal_record(db, owner, goal_id).updated_at.isoformat() != version:
                    raise stale()
                context = {'goalVersion': version}
                message = f'Декомпозиция цели «{goal_context["title"]}»'
                pending = True
            else:
                message = prompt
                try:
                    proposed, context, pending = self.prepare_command(db, owner, classification, refs, references)
                except (ValueError, OverflowError):
                    raise invalid_response() from None
            return self.store(db, owner, kind, goal_id, message, proposed, context, pending, answer.model, latency)

    @staticmethod
    def prepare_command(db, owner, data, refs, references):
        if data.action == 'LIST':
            return {'action': 'LIST', 'tasks': priority_tasks(db, owner)}, {}, False
        if data.action == 'UNSUPPORTED':
            return {'action': 'UNSUPPORTED', 'message': 'Запрос не относится к поддерживаемым действиям планировщика.'}, {}, False
        if data.action == 'CLARIFY':
            return {'action': 'CLARIFY', 'message': redact(data.message)}, {}, False
        if data.targetRef and (data.targetRef not in refs or refs[data.targetRef][0] != data.kind):
            raise ValueError('Unknown reference')
        if data.targetRef:
            title = next(item['title'] for item in references if item['ref'] == data.targetRef)
            same = [item for item in references if item['kind'] == data.kind and item['title'].casefold() == title.casefold()]
            if len(same) > 1:
                return {'action': 'CLARIFY', 'message': 'У нескольких записей это название. Уточните, какую нужно изменить.'}, {}, False
        fields = dict(data.fields)
        if 'categoryId' in fields or 'goalId' in fields:
            raise ValueError('Unexpected ID')
        for name, (kind, field) in REF_TYPES.items():
            if name not in fields:
                continue
            ref = fields.pop(name)
            if ref is not None and (not isinstance(ref, str) or ref not in refs or refs[ref][0] != kind):
                raise ValueError('Unknown link')
            fields[field] = refs[ref][1] if ref is not None else None
        command = CommandAction(action=data.action, kind=data.kind, targetId=refs[data.targetRef][1] if data.targetRef else None, fields=fields)
        proposed, _, target = validated_command(db, owner, command)
        version = target.version if target else None
        if target and version != refs[data.targetRef][2]:
            raise stale()
        return proposed, {'targetVersion': version}, True

    @staticmethod
    def store(db, owner, kind, goal_id, request, result, context, pending, model, latency):
        enabled = history_enabled(db, owner)
        if not pending and not enabled:
            now = datetime.now(UTC)
            return dict(id=uuid4(), kind=kind, status='ACCEPTED', goalId=goal_id, requestText='', result=result,
                        finalData=result, model=model, latencyMs=latency, createdAt=now, decidedAt=now)
        row = db.execute(text(f"""
            INSERT INTO planner.ai_proposals (user_id, kind, goal_id, request_text, context, response_data,
                                               status, final_data, decided_at, model, latency_ms)
            VALUES (:owner, CAST(:kind AS planner.proposal_kind), :goal, :request, CAST(:context AS jsonb),
                    CAST(:result AS jsonb), CAST(:status AS planner.proposal_status), CAST(:final AS jsonb),
                    CASE WHEN :pending THEN NULL ELSE now() END, :model, :latency)
            RETURNING {PROPOSAL_COLUMNS}
        """), dict(owner=owner, kind=kind, goal=goal_id, request=request if enabled else '',
                   context=json.dumps(context), result=json.dumps(result), status='PENDING' if pending else 'ACCEPTED',
                   final=None if pending else json.dumps(result), pending=pending, model=model, latency=latency)).one()
        return public_assistant(row)

    @staticmethod
    def reject(db, owner, row):
        if row.status == 'REJECTED':
            return public_assistant(row)
        if row.status != 'PENDING':
            raise decided()
        return dispose_decision(db, owner, row, 'REJECTED')

    @staticmethod
    def apply(db, owner, row, edited):
        supplied = row.response_data if edited is None else edited
        if row.kind == 'COMMAND' and row.response_data['action'] not in {'CREATE', 'UPDATE'}:
            raise decided()
        try:
            if row.kind == 'DECOMPOSE':
                final = Decomposition.model_validate(supplied).model_dump(mode='json')
                submission = final
                values = None
            else:
                command = CommandAction.model_validate(supplied)
                submission = command.model_dump(mode='json', exclude_none=True)
                if any(submission.get(name) != row.response_data.get(name)
                       for name in ('action', 'kind', 'targetId')):
                    raise ValueError('Cannot change the target or action')
                if row.status == 'PENDING':
                    final, values, target = validated_command(db, owner, command)
                    if target and target.version != row.context['targetVersion']:
                        raise stale()
                else:
                    final = submission
                    values = None
        except (ValueError, OverflowError):
            raise AccountError(422, 'VALIDATION_ERROR', 'Проверьте поля и ссылки предложения.') from None
        if row.status != 'PENDING':
            if row.final_data and row.final_data.get('submitted') == submission:
                return public_assistant(row)
            raise decided()
        if row.kind == 'DECOMPOSE':
            if not row.goal_id or goal_record(db, owner, row.goal_id).updated_at.isoformat() != row.context['goalVersion']:
                raise stale()
            payload = json.dumps(final)
            ids = [str(identifier) for identifier in db.scalars(text("""
                SELECT * FROM planner.apply_decomposition(:owner, :id, CAST(:payload AS jsonb))
            """), dict(owner=owner, id=row.id, payload=payload))]
            result = final | {'taskIds': ids, 'submitted': final}
            updated = db.execute(text(f"""
                UPDATE planner.ai_proposals SET final_data=CAST(:result AS jsonb)
                WHERE user_id=:owner AND id=:id RETURNING {PROPOSAL_COLUMNS}
            """), dict(owner=owner, id=row.id, result=json.dumps(result))).one_or_none()
            if updated is not None:
                return public_assistant(updated)
            return dict(public_assistant(row), status='EDITED' if final['tasks'] != row.response_data['tasks'] else 'ACCEPTED',
                        finalData=final | {'taskIds': ids}, decidedAt=datetime.now(UTC))
        from app.routers.planner import write_record

        changes = values.model_dump(exclude_unset=True)
        if command.kind == 'TASK':
            repo = TaskRepository(db)
            record = (repo.create(owner, changes | {'source': 'AI'}) if command.action == 'CREATE' else
                      repo.update(owner, command.targetId, changes))
            identifier = record.id
        else:
            identifier = write_record(db, 'calendar_events', owner, changes, command.targetId)['id']
        return dispose_decision(db, owner, row, 'ACCEPTED' if final == row.response_data else 'EDITED',
                                final | {'objectId': str(identifier), 'submitted': submission})
