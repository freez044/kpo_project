"""Collect a planner snapshot, store proposals, and apply confirmed intervals."""
import json
from datetime import UTC, datetime, timedelta
from time import perf_counter
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi.encoders import jsonable_encoder
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, model_validator
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from app.accounts import AccountError
from app.ai_client import invalid_response, unavailable
from app.request_logging import logger
from app.routers.sync import lock_planner

MAX_TASKS = 30
MAX_BUSY_INTERVALS = 500
MAX_DURATION = 31 * 24 * 60
INACTIVE = {'DONE', 'CANCELLED', 'IN_HOLD'}

TASKS = """
    SELECT t.id, t.title, t.status::text AS status, t.priority::text AS priority,
           t.goal_id, t.duration_minutes, t.updated_at,
           least(t.deadline, g.deadline) AS deadline, g.status::text AS goal_status
    FROM planner.tasks t LEFT JOIN planner.goals g ON (g.id, g.user_id) = (t.goal_id, t.user_id)
    WHERE t.user_id = :owner
"""

UNSCHEDULED = """ AND NOT EXISTS (
    SELECT 1 FROM planner.schedule_items s WHERE s.user_id=:owner AND s.task_id=t.id
)"""

PROPOSALS = """
    SELECT id, context, response_data, final_data, status, created_at, decided_at, latency_ms
    FROM planner.ai_proposals
    WHERE user_id = :owner AND schedule_key IS NOT NULL
"""


class Contract(BaseModel):
    model_config = ConfigDict(extra='forbid')


class ScheduleRequest(Contract):
    windowFrom: AwareDatetime | None = None
    windowUntil: AwareDatetime | None = None
    taskId: UUID | None = None
    goalId: UUID | None = None
    replaceExisting: bool = False

    @model_validator(mode='after')
    def valid_scope(self):
        if self.taskId is not None and self.goalId is not None:
            raise ValueError('Choose one scheduling scope')
        if (self.windowFrom is None) != (self.windowUntil is None):
            raise ValueError('Supply both window bounds')
        if self.windowFrom is not None:
            self.windowFrom = self.windowFrom.astimezone(UTC)
            self.windowUntil = self.windowUntil.astimezone(UTC)
            if not timedelta(0) < self.windowUntil - self.windowFrom <= timedelta(days=31):
                raise ValueError('Invalid planning window')
        return self


class Slot(Contract):
    taskId: UUID
    startAt: AwareDatetime
    endAt: AwareDatetime

    @model_validator(mode='after')
    def valid_interval(self):
        self.startAt = self.startAt.astimezone(UTC)
        self.endAt = self.endAt.astimezone(UTC)
        if self.endAt <= self.startAt:
            raise ValueError('Invalid interval')
        return self


class ProposedSlot(Slot):
    reason: str = Field(min_length=1, max_length=300)


class Unscheduled(Contract):
    taskId: UUID
    reason: Literal['INACTIVE', 'DURATION_REQUIRED', 'NO_FREE_SLOT']


class Proposal(Contract):
    schemaVersion: Literal[1]
    items: list[ProposedSlot] = Field(max_length=MAX_TASKS)
    unscheduled: list[Unscheduled] = Field(max_length=MAX_TASKS)


class Edit(Contract):
    items: list[Slot] = Field(min_length=1, max_length=MAX_TASKS)


class ApplyProposal(Contract):
    finalData: Edit | None = None


def not_found():
    return AccountError(404, 'NOT_FOUND', 'Запись не найдена.')


def stale():
    return AccountError(409, 'AI_PROPOSAL_STALE', 'Данные планирования изменились. Создайте новое предложение.')


def decided():
    return AccountError(409, 'AI_PROPOSAL_DECIDED', 'По предложению уже принято другое решение.')


def _utc_string(value):
    return value.astimezone(UTC).isoformat() if value is not None else None


def _task_context(row):
    status = row.status if row.goal_status in {None, 'ACTIVE'} else 'IN_HOLD'
    return {
        'id': str(row.id),
        'status': status,
        'priority': row.priority,
        'deadline': _utc_string(row.deadline),
        'durationMinutes': row.duration_minutes,
        'version': _utc_string(row.updated_at),
        'goalId': str(row.goal_id) if row.goal_id is not None else None,
        'goalStatus': row.goal_status,
    }


def _busy(db, owner, start, end, ignored=()):
    merged = []
    for row in db.execute(text("""
        SELECT start_at, end_at FROM planner.calendar_items(:owner, :start, :end)
        WHERE kind <> 'SCHEDULE_ITEM' OR NOT (id = ANY(CAST(:ignored AS uuid[])))
        ORDER BY start_at, end_at
    """), dict(owner=owner, start=start, end=end, ignored=list(ignored))):
        interval = (max(start, row.start_at), min(end, row.end_at))
        if merged and interval[0] <= merged[-1][1]:
            merged[-1] = (merged[-1][0], max(merged[-1][1], interval[1]))
        else:
            merged.append(interval)
    return merged


def _previous_intervals(db, owner, tasks):
    rows = db.execute(text("""
        SELECT id, task_id, title, start_at, end_at FROM planner.schedule_items
        WHERE user_id=:owner AND task_id = ANY(CAST(:tasks AS uuid[])) ORDER BY id
    """), dict(owner=owner, tasks=list(tasks)))
    return [dict(id=str(row.id), taskId=str(row.task_id), title=row.title,
                 startAt=_utc_string(row.start_at), endAt=_utc_string(row.end_at)) for row in rows]


def _check_slots(slots, window, tasks, busy):
    occupied = list(busy)
    seen = set()
    for slot in slots:
        task = tasks.get(slot.taskId)
        if task is None or slot.taskId in seen:
            raise ValueError('Unknown or duplicate task')
        if task['status'] in INACTIVE or task['durationMinutes'] is None:
            raise ValueError('Ineligible task')
        start, end = slot.startAt, slot.endAt
        if start < window.windowFrom or end > window.windowUntil:
            raise ValueError('Slot outside planning window')
        if end - start != timedelta(minutes=task['durationMinutes']):
            raise ValueError('Invalid slot duration')
        deadline = task['deadline']
        if deadline and end > datetime.fromisoformat(deadline):
            raise ValueError('Task deadline exceeded')
        if any(start < busy_end and busy_start < end for busy_start, busy_end in occupied):
            raise ValueError('Slot overlaps an occupied interval')
        occupied.append((start, end))
        seen.add(slot.taskId)
    return seen, sorted(occupied)


def _can_fit(window, task, occupied):
    cursor = window.windowFrom
    limit = window.windowUntil
    if task['deadline']:
        limit = min(limit, datetime.fromisoformat(task['deadline']))
    duration = timedelta(minutes=task['durationMinutes'])
    for start, end in occupied:
        if min(start, limit) - cursor >= duration:
            return True
        cursor = max(cursor, end)
        if limit - cursor < duration:
            return False
    return limit - cursor >= duration


def _validate_response(raw, window, tasks, busy):
    try:
        proposal = Proposal.model_validate(raw)
        seen, occupied = _check_slots(proposal.items, window, tasks, busy)
        for item in proposal.unscheduled:
            task = tasks.get(item.taskId)
            if task is None or item.taskId in seen:
                raise ValueError('Unknown or duplicate task')
            if task['status'] in INACTIVE:
                expected = 'INACTIVE'
            elif task['durationMinutes'] is None:
                expected = 'DURATION_REQUIRED'
            else:
                expected = 'NO_FREE_SLOT'
                if _can_fit(window, task, occupied):
                    raise ValueError('Unscheduled task has a free slot')
            if item.reason != expected:
                raise ValueError('Incorrect unscheduled reason')
            seen.add(item.taskId)
        if seen != tasks.keys():
            raise ValueError('Missing tasks')
    except ValueError:
        raise invalid_response() from None
    return proposal


def _public(row):
    context = row.context
    result = dict(
        id=row.id, kind='SCHEDULE', status=row.status, trigger=context['trigger'],
        taskId=context['taskId'], goalId=context['goalId'],
        windowFrom=context['windowFrom'], windowUntil=context['windowUntil'], timezone=context['timezone'],
        result=row.response_data, appliedItems=row.final_data['scheduleItems'] if row.final_data else None,
        createdAt=row.created_at, decidedAt=row.decided_at, latencyMs=row.latency_ms,
    )
    if context.get('replacedItems'):
        result['replacedItems'] = context['replacedItems']
    return result


def _proposal(db, owner, proposal_id, *, lock=False):
    suffix = ' FOR UPDATE' if lock else ''
    row = db.execute(text(PROPOSALS + ' AND id=:id' + suffix), dict(owner=owner, id=proposal_id)).one_or_none()
    if row is None:
        raise not_found()
    return row


def _decide(db, owner, row, status, final=None):
    update = """
        UPDATE planner.ai_proposals SET status=CAST(:status AS planner.proposal_status),
            final_data=CAST(:final AS jsonb)
        WHERE id=:id AND user_id=:owner
        RETURNING id, context, response_data, final_data, status, created_at, decided_at, latency_ms
    """
    updated = db.execute(text(update), dict(owner=owner, id=row.id, status=status,
                                           final=json.dumps(final) if final is not None else None)).one()
    history = db.scalar(text('SELECT ai_history_enabled FROM planner.users WHERE id=:owner'), {'owner': owner})
    if not history:
        db.execute(text('DELETE FROM planner.ai_proposals WHERE id=:id AND user_id=:owner'),
                   dict(owner=owner, id=row.id))
    return _public(updated)


class ScheduleService:
    def __init__(self, engine, client):
        self.engine = engine
        self.client = client

    def enqueue(self, background, owner, request_id, *, task_id=None, goal_id=None):
        if not self.client.configured:
            return
        scope = ScheduleRequest(taskId=task_id, goalId=goal_id)
        trigger = 'TASK_CREATED' if task_id is not None else 'GOAL_CREATED'
        key = f'{trigger}:{task_id or goal_id}'
        background.add_task(self._automatic, owner, scope, key, request_id, trigger)

    def _automatic(self, owner, scope, key, request_id, trigger):
        try:
            self.generate(owner, scope, key, request_id, trigger)
        except (AccountError, SQLAlchemyError) as exc:
            logger.warning('request_id=%s ai_trigger=%s failure=%s',
                           request_id, trigger, getattr(exc, 'code', None) or type(exc).__name__)

    def generate(self, owner, scope, key, request_id, trigger='USER_REQUEST', *, request_text=None):
        if not self.client.configured:
            raise unavailable()
        request = scope.model_dump(mode='json')
        if not scope.replaceExisting:
            request.pop('replaceExisting')  # Keep existing idempotency keys valid.
        with Session(self.engine) as db, db.begin():
            lock_planner(db, owner)
            existing = self._existing(db, owner, key, request)
            if existing is not None:
                return _public(existing)
            window, timezone, candidates, busy, previous = self._snapshot(db, owner, scope)

        start = perf_counter()
        tasks = {row.id: _task_context(row) for row in candidates}
        payload = {
            'schemaVersion': 1, 'trigger': trigger, 'idempotencyKey': key,
            'taskId': request['taskId'], 'goalId': request['goalId'], 'timezone': timezone,
            'windowFrom': _utc_string(window.windowFrom), 'windowUntil': _utc_string(window.windowUntil),
            'tasks': [
                {name: task[name] for name in ('id', 'status', 'priority', 'deadline', 'durationMinutes')}
                | {'title': f'Задача {index}'}
                for index, task in enumerate(tasks.values(), 1)
            ],
            'busyIntervals': [{'startAt': _utc_string(start), 'endAt': _utc_string(end)} for start, end in busy],
        }
        raw = self.client.generate(payload, request_id)
        proposal = _validate_response(raw, window, tasks, busy)
        planned = {str(item.taskId) for item in proposal.items}
        keep = [(datetime.fromisoformat(item['startAt']), datetime.fromisoformat(item['endAt']))
                for item in previous if item['taskId'] not in planned]
        if any(item.startAt < end and start < item.endAt for item in proposal.items for start, end in keep):
            raise invalid_response()
        latency = round(1000 * (perf_counter() - start))
        context = {
            'request': request, 'trigger': trigger, 'taskId': request['taskId'], 'goalId': request['goalId'],
            'timezone': timezone, 'windowFrom': payload['windowFrom'], 'windowUntil': payload['windowUntil'],
            'tasks': {str(task_id): task for task_id, task in tasks.items()},
        }
        if scope.replaceExisting:
            context.update(replaceExisting=True, previous=previous,
                           replacedItems=[item for item in previous if item['taskId'] in planned])
        with Session(self.engine) as db, db.begin():
            lock_planner(db, owner)
            existing = self._existing(db, owner, key, request)
            if existing is not None:
                return _public(existing)
            history = db.scalar(text('SELECT ai_history_enabled FROM planner.users WHERE id=:owner'), {'owner': owner})
            label = 'Расписание' if request_text is None else request_text if history else ''
            row = db.execute(text("""
                INSERT INTO planner.ai_proposals
                    (user_id, kind, request_text, schedule_key, context, response_data, model, latency_ms)
                VALUES (:owner, 'SCHEDULE', :label, :key, CAST(:context AS jsonb),
                    CAST(:proposal AS jsonb), 'schedule-service', :latency)
                RETURNING id, context, response_data, final_data, status, created_at, decided_at, latency_ms
            """), dict(owner=owner, key=key, label=label, context=json.dumps(context),
                       proposal=proposal.model_dump_json(), latency=latency)).one()
            return _public(row)

    @staticmethod
    def _existing(db, owner, key, request):
        row = db.execute(text(PROPOSALS + ' AND schedule_key=:key'), dict(owner=owner, key=key)).one_or_none()
        if row is not None and row.context['request'] != request:
            raise AccountError(409, 'AI_IDEMPOTENCY_CONFLICT', 'Ключ уже использован с другими параметрами.')
        return row

    @staticmethod
    def _snapshot(db, owner, scope):
        timezone = db.scalar(text('SELECT timezone FROM planner.users WHERE id=:owner'), {'owner': owner})
        if scope.taskId is not None and db.scalar(text("""
            SELECT id FROM planner.tasks WHERE user_id=:owner AND id=:id
        """), dict(owner=owner, id=scope.taskId)) is None:
            raise not_found()
        if scope.goalId is not None and db.scalar(text("""
            SELECT id FROM planner.goals WHERE user_id=:owner AND id=:id
        """), dict(owner=owner, id=scope.goalId)) is None:
            raise not_found()
        window = scope
        now = datetime.now(UTC)
        if scope.windowFrom is None:
            start = now.replace(second=0, microsecond=0) + timedelta(minutes=5 - now.minute % 5)
            window = scope.model_copy(update={'windowFrom': start, 'windowUntil': start + timedelta(days=7)})
        elif scope.windowUntil <= now:
            raise AccountError(422, 'AI_INVALID_WINDOW', 'Окно планирования уже закончилось.')
        try:
            ZoneInfo(timezone)
        except (KeyError, ValueError):
            timezone = 'UTC'
        candidates = db.execute(text(TASKS + """
            AND NOT EXISTS (
                SELECT 1 FROM planner.schedule_items s WHERE s.user_id=:owner AND s.task_id=t.id
                AND (NOT :replace OR s.start_at < :future OR s.end_at > :until)
            )
            AND (CAST(:task AS uuid) IS NULL OR t.id=:task)
            AND (CAST(:goal AS uuid) IS NULL OR t.goal_id=:goal)
            AND (t.duration_minutes IS NULL OR t.duration_minutes <= :max_duration)
            AND (CAST(:task AS uuid) IS NOT NULL OR (
                t.status IN ('BACKLOG', 'PLANNED', 'IN_PROGRESS')
                AND (g.status IS NULL OR g.status = 'ACTIVE')
                AND (least(t.deadline, g.deadline) IS NULL OR least(t.deadline, g.deadline) > :start)
            ))
            ORDER BY t.priority DESC, least(t.deadline, g.deadline) NULLS LAST, t.id
            LIMIT :limit
        """), dict(owner=owner, task=scope.taskId, goal=scope.goalId, start=window.windowFrom,
                   replace=scope.replaceExisting, future=max(now, window.windowFrom), until=window.windowUntil,
                   max_duration=MAX_DURATION, limit=MAX_TASKS)).all()
        eligible = [task.id for task in candidates if task.status not in INACTIVE and task.duration_minutes is not None]
        previous = _previous_intervals(db, owner, eligible) if scope.replaceExisting else []
        busy = _busy(db, owner, window.windowFrom, window.windowUntil, [item['id'] for item in previous])
        if len(busy) > MAX_BUSY_INTERVALS:
            raise AccountError(422, 'AI_CONTEXT_TOO_LARGE', 'Выберите более короткое окно планирования.')
        return window, timezone, candidates, busy, previous

    @staticmethod
    def list(db, owner, limit, offset):
        rows = db.execute(text(PROPOSALS + ' ORDER BY created_at DESC, id DESC LIMIT :limit OFFSET :offset'),
                          dict(owner=owner, limit=limit, offset=offset))
        return [_public(row) for row in rows]

    @staticmethod
    def get(db, owner, proposal_id):
        return _public(_proposal(db, owner, proposal_id))

    @staticmethod
    def reject(db, owner, proposal_id):
        row = _proposal(db, owner, proposal_id, lock=True)
        if row.status == 'REJECTED':
            return _public(row)
        if row.status != 'PENDING':
            raise decided()
        return _decide(db, owner, row, 'REJECTED')

    @staticmethod
    def apply(db, owner, proposal_id, data):
        row = _proposal(db, owner, proposal_id, lock=True)
        original = [Slot.model_validate({name: item[name] for name in Slot.model_fields})
                    for item in row.response_data['items']]
        slots = data.finalData.items if data and data.finalData else original
        original_items, final_items = [
            [slot.model_dump(mode='json', include=set(Slot.model_fields))
             for slot in sorted(items, key=lambda slot: slot.taskId)]
            for items in (original, slots)
        ]
        if row.status != 'PENDING':
            if row.final_data is not None and final_items == row.final_data['items']:
                return _public(row)
            raise decided()
        if not slots:
            raise AccountError(422, 'AI_EMPTY_PROPOSAL', 'В предложении нет интервалов для применения.')
        snapshot = row.context
        window = ScheduleRequest(windowFrom=snapshot['windowFrom'], windowUntil=snapshot['windowUntil'])
        if any(str(slot.taskId) not in snapshot['tasks'] for slot in slots):
            raise AccountError(422, 'AI_INVALID_INTERVALS', 'Задача отсутствует в снимке предложения.')
        task_ids = [slot.taskId for slot in slots]
        replacing = snapshot.get('replaceExisting', False)
        current = db.execute(text(TASKS + ('' if replacing else UNSCHEDULED) + ' AND t.id = ANY(CAST(:ids AS uuid[]))'),
                             dict(owner=owner, ids=[slot.taskId for slot in slots])).all()
        tasks = {task.id: _task_context(task) for task in current}
        if any(tasks.get(slot.taskId) != snapshot['tasks'][str(slot.taskId)] for slot in slots):
            raise stale()
        now = datetime.now(UTC)
        if any(slot.startAt < now for slot in slots):
            raise stale()
        previous = []
        if replacing:
            previous = _previous_intervals(db, owner, task_ids)
            selected = {str(task_id) for task_id in task_ids}
            if previous != [item for item in snapshot['previous'] if item['taskId'] in selected]:
                raise stale()
            if any(datetime.fromisoformat(item['startAt']) < now for item in previous):
                raise stale()
        ignored = [item['id'] for item in previous]
        busy = _busy(db, owner, window.windowFrom, window.windowUntil, ignored)
        try:
            _check_slots(slots, window, tasks, [])
        except ValueError:
            raise AccountError(422, 'AI_INVALID_INTERVALS', 'Некорректные интервалы предложения.') from None
        if any(slot.startAt < end and start < slot.endAt for slot in slots for start, end in busy):
            raise stale()
        if ignored:
            db.execute(text('DELETE FROM planner.schedule_items WHERE user_id=:owner AND id=ANY(CAST(:ids AS uuid[]))'),
                       dict(owner=owner, ids=ignored))

        titles = {task.id: task.title for task in current}
        created = []
        for slot in slots:
            interval_id = db.scalar(text("""
                INSERT INTO planner.schedule_items (user_id, task_id, title, start_at, end_at)
                VALUES (:owner, :task, :title, :start, :end) RETURNING id
            """), dict(owner=owner, task=slot.taskId, title=titles[slot.taskId], start=slot.startAt, end=slot.endAt))
            created.append(dict(id=interval_id, taskId=slot.taskId, title=titles[slot.taskId],
                                startAt=slot.startAt, endAt=slot.endAt))
        status = 'ACCEPTED' if final_items == original_items else 'EDITED'
        return _decide(db, owner, row, status, dict(items=final_items, scheduleItems=jsonable_encoder(created)))
