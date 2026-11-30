"""Collect a planner snapshot, store proposals, and apply confirmed intervals."""
import json
from datetime import UTC, datetime, time, timedelta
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
from app.ai_client import invalid_response, timed_out, unavailable
from app.ai_privacy import redact
from app.request_logging import logger
from app.routers.sync import lock_planner

MAX_TASKS = 30
MAX_BUSY_INTERVALS = 500
MAX_DURATION = 31 * 24 * 60
MIN_START_BUFFER = timedelta(minutes=5)
# The service has at most 45 seconds. Reserve a minute before constructing its context.
GENERATION_RESERVE = timedelta(minutes=1)
INACTIVE = {'DONE', 'CANCELLED', 'IN_HOLD'}

TASKS = """
    SELECT t.id, t.title, t.description, t.source::text AS source,
           t.status::text AS status, t.priority::text AS priority,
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


class DurationEstimate(Contract):
    taskId: UUID
    durationMinutes: int = Field(strict=True, ge=1, le=MAX_DURATION)


class Proposal(Contract):
    schemaVersion: Literal[1]
    items: list[ProposedSlot] = Field(max_length=MAX_TASKS)
    unscheduled: list[Unscheduled] = Field(max_length=MAX_TASKS)
    durationEstimates: list[DurationEstimate] = Field(default_factory=list, max_length=MAX_TASKS)


class EditedSlot(Slot):
    durationMinutes: int | None = Field(default=None, strict=True, ge=1, le=MAX_DURATION)


class Edit(Contract):
    items: list[EditedSlot] = Field(min_length=1, max_length=MAX_TASKS)


class ApplyProposal(Contract):
    finalData: Edit | None = None


def not_found():
    return AccountError(404, 'NOT_FOUND', 'Запись не найдена.')


def stale(reason='Данные планирования изменились.'):
    return AccountError(409, 'AI_PROPOSAL_STALE', f'{reason} Составьте расписание повторно.')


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


def _model_task(row, task, index):
    data = {name: task[name] for name in ('id', 'status', 'priority', 'deadline', 'durationMinutes')}
    data['title'] = f'Задача {index}'
    if task['durationMinutes'] is None and task['status'] not in INACTIVE and row.source != 'ORIOKS':
        data['title'] = redact(row.title)[:200].strip() or data['title']
        description = redact(row.description or '')[:1000].strip()
        if description:
            data['description'] = description
    return data


def _profile(db, owner):
    profile = dict(db.execute(text("""
        SELECT timezone, workday_start, workday_end FROM planner.users WHERE id=:owner
    """), {'owner': owner}).mappings().one())
    try:
        ZoneInfo(profile['timezone'])
    except (KeyError, ValueError):
        profile['timezone'] = 'UTC'
    return profile


def _working_intervals(window, timezone, workday_start, workday_end):
    zone = ZoneInfo(timezone)
    day = window.windowFrom.astimezone(zone).date()
    last = window.windowUntil.astimezone(zone).date()
    while day <= last:
        tomorrow = day + timedelta(days=1)
        midnight = datetime.combine(day, time.min, zone)
        next_midnight = datetime.combine(tomorrow, time.min, zone)
        day = tomorrow
        if midnight.utcoffset() == next_midnight.utcoffset():
            start = datetime.combine(midnight.date(), workday_start, zone).astimezone(UTC)
            end = datetime.combine(midnight.date(), workday_end, zone).astimezone(UTC)
            start, end = max(start, window.windowFrom), min(end, window.windowUntil)
            if start < end:
                yield start, end
            continue

        # On clock changes wall time can repeat or be skipped.
        cursor, stop = midnight.astimezone(UTC), next_midnight.astimezone(UTC)
        start = None
        while cursor <= stop:
            local = cursor.astimezone(zone)
            if cursor < stop and local.date() == midnight.date() and workday_start <= local.time() < workday_end:
                if start is None:
                    start = cursor
            elif start is not None:
                interval = (max(start, window.windowFrom), min(cursor, window.windowUntil))
                if interval[0] < interval[1]:
                    yield interval
                start = None
            cursor += timedelta(minutes=1)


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


def _check_slots(slots, window, tasks, busy, working):
    occupied = list(busy)
    seen = set()
    for slot in slots:
        task = tasks.get(slot.taskId)
        if task is None or slot.taskId in seen:
            raise ValueError('Unknown or duplicate task')
        if task['status'] in INACTIVE or task['durationMinutes'] is None:
            raise ValueError('Ineligible task')
        start, end = slot.startAt, slot.endAt
        if start < window.windowFrom or end > window.windowUntil or not any(
            left <= start and end <= right for left, right in working
        ):
            raise ValueError('Slot outside working hours')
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


def _can_fit(task, occupied, working):
    deadline = datetime.fromisoformat(task['deadline']) if task['deadline'] else None
    duration = timedelta(minutes=task['durationMinutes'] or 1)
    for cursor, limit in working:
        if deadline:
            limit = min(limit, deadline)
        for start, end in occupied:
            if min(start, limit) - cursor >= duration:
                return True
            cursor = max(cursor, end)
            if limit - cursor < duration:
                break
        if limit - cursor >= duration:
            return True
    return False


def _validate_response(raw, window, tasks, busy, working):
    try:
        proposal = Proposal.model_validate(raw)
        estimates = {}
        for estimate in proposal.durationEstimates:
            task = tasks.get(estimate.taskId)
            if (task is None or estimate.taskId in estimates or task['durationMinutes'] is not None
                    or task['status'] in INACTIVE):
                raise ValueError('Unexpected duration estimate')
            estimates[estimate.taskId] = estimate.durationMinutes
        effective = {task_id: task | {'durationMinutes': estimates.get(task_id, task['durationMinutes'])}
                     for task_id, task in tasks.items()}
        seen, occupied = _check_slots(proposal.items, window, effective, busy, working)
        for item in proposal.unscheduled:
            task = effective.get(item.taskId)
            if task is None or item.taskId in seen:
                raise ValueError('Unknown or duplicate task')
            if task['status'] in INACTIVE:
                expected = 'INACTIVE'
            elif task['durationMinutes'] is None:
                expected = 'DURATION_REQUIRED'
            else:
                expected = 'NO_FREE_SLOT'
                if _can_fit(task, occupied, working):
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
            if getattr(exc, 'code', None) in {'AI_NO_TASKS', 'AI_NO_FREE_TIME', 'AI_DURATION_REQUIRED'}:
                return
            logger.warning('request_id=%s ai_trigger=%s failure=%s',
                           request_id, trigger, getattr(exc, 'code', None) or type(exc).__name__)

    def generate(self, owner, scope, key, request_id, trigger='USER_REQUEST', *, request_text=None, deadline=None):
        request = scope.model_dump(mode='json')
        if not scope.replaceExisting:
            request.pop('replaceExisting')  # Keep existing idempotency keys valid.
        with Session(self.engine) as db, db.begin():
            lock_planner(db, owner)
            existing = self._existing(db, owner, key, request)
            if existing is not None:
                return _public(existing)
            window, profile, candidates, busy, previous = self._snapshot(db, owner, scope)

        start = perf_counter()
        tasks = {row.id: _task_context(row) for row in candidates}
        timezone = profile['timezone']
        working = list(_working_intervals(window, **profile))
        eligible = [task for task in tasks.values() if task['status'] not in INACTIVE]
        if not eligible:
            raise AccountError(422, 'AI_NO_TASKS', 'Нет подходящих задач. Добавьте активную задачу без интервала или выберите другой период.')
        if not any(_can_fit(task, busy, working) for task in eligible):
            raise AccountError(422, 'AI_NO_FREE_TIME', 'Задачи не помещаются в свободные рабочие часы до дедлайна. Расширьте период или проверьте календарь и настройки профиля.')
        if not self.client.configured:
            raise unavailable()
        payload = {
            'schemaVersion': 1, 'trigger': trigger, 'idempotencyKey': key,
            'taskId': request['taskId'], 'goalId': request['goalId'], 'timezone': timezone,
            'windowFrom': _utc_string(window.windowFrom), 'windowUntil': _utc_string(window.windowUntil),
            'tasks': [
                _model_task(row, tasks[row.id], index) for index, row in enumerate(candidates, 1)
            ],
            'availableIntervals': [{'startAt': _utc_string(a), 'endAt': _utc_string(b)} for a, b in working],
            'busyIntervals': [{'startAt': _utc_string(start), 'endAt': _utc_string(end)} for start, end in busy],
        }
        if deadline is not None:
            seconds = int(deadline - perf_counter()) - 3
            if seconds < 1:
                raise timed_out()
            payload['timeBudgetSeconds'] = min(seconds, 45)
        raw = self.client.generate(payload, request_id)
        proposal = _validate_response(raw, window, tasks, busy, working)
        if not proposal.items:
            if any(task.reason == 'DURATION_REQUIRED' for task in proposal.unscheduled):
                raise AccountError(422, 'AI_DURATION_REQUIRED', 'Не удалось оценить длительность задач. Укажите её в карточках задач и повторите.')
            raise AccountError(422, 'AI_NO_FREE_TIME', 'В выбранном периоде нет свободного интервала нужной длительности. Расширьте период или сократите задачи.')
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
            'workday': [profile['workday_start'].isoformat(), profile['workday_end'].isoformat()],
        }
        if scope.replaceExisting:
            context.update(replaceExisting=True, previous=previous,
                           replacedItems=[item for item in previous if item['taskId'] in planned])
        with Session(self.engine) as db, db.begin():
            lock_planner(db, owner)
            existing = self._existing(db, owner, key, request)
            if existing is not None:
                return _public(existing)
            if min(item.startAt for item in proposal.items) < datetime.now(UTC) + MIN_START_BUFFER:
                raise stale('Ответ модели пришёл слишком поздно для первого интервала.')
            history = db.scalar(text('SELECT ai_history_enabled FROM planner.users WHERE id=:owner'), {'owner': owner})
            label = 'Расписание' if request_text is None else request_text if history else ''
            row = db.execute(text("""
                INSERT INTO planner.ai_proposals
                    (user_id, kind, request_text, schedule_key, context, response_data, model, latency_ms)
                VALUES (:owner, 'SCHEDULE', :label, :key, CAST(:context AS jsonb),
                    CAST(:proposal AS jsonb), 'schedule-service', :latency)
                RETURNING id, context, response_data, final_data, status, created_at, decided_at, latency_ms
            """), dict(owner=owner, key=key, label=label, context=json.dumps(context),
                       proposal=proposal.model_dump_json(exclude_defaults=True), latency=latency)).one()
            return _public(row)

    @staticmethod
    def _existing(db, owner, key, request):
        row = db.execute(text(PROPOSALS + ' AND schedule_key=:key'), dict(owner=owner, key=key)).one_or_none()
        if row is not None and row.context['request'] != request:
            raise AccountError(409, 'AI_IDEMPOTENCY_CONFLICT', 'Ключ уже использован с другими параметрами.')
        return row

    @staticmethod
    def _snapshot(db, owner, scope):
        profile = _profile(db, owner)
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
        floor = now + MIN_START_BUFFER + GENERATION_RESERVE
        earliest = floor if not (floor.second or floor.microsecond) else floor.replace(second=0, microsecond=0) + timedelta(minutes=1)
        if scope.windowFrom is None:
            window = scope.model_copy(update={'windowFrom': earliest, 'windowUntil': earliest + timedelta(days=7)})
        elif scope.windowUntil <= earliest:
            raise AccountError(422, 'AI_INVALID_WINDOW', 'Период закончился или начинается слишком скоро. Выберите более позднее окончание.')
        elif scope.windowFrom < earliest:
            window = scope.model_copy(update={'windowFrom': earliest})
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
        eligible = [task.id for task in candidates if task.status not in INACTIVE]
        previous = _previous_intervals(db, owner, eligible) if scope.replaceExisting else []
        busy = _busy(db, owner, window.windowFrom, window.windowUntil, [item['id'] for item in previous])
        if len(busy) > MAX_BUSY_INTERVALS:
            raise AccountError(422, 'AI_CONTEXT_TOO_LARGE', 'Выберите более короткое окно планирования.')
        return window, profile, candidates, busy, previous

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
        estimates = {UUID(item['taskId']): item['durationMinutes'] for item in row.response_data.get('durationEstimates', [])}
        original = [EditedSlot.model_validate({name: item[name] for name in Slot.model_fields}
                                             | {'durationMinutes': estimates.get(UUID(item['taskId']))})
                    for item in row.response_data['items']]
        slots = data.finalData.items if data and data.finalData else original
        slots = [
            slot.model_copy(update={'durationMinutes': estimates[slot.taskId]})
            if slot.durationMinutes is None and slot.taskId in estimates else slot for slot in slots
        ]
        original_items, final_items = [
            [slot.model_dump(mode='json', exclude_none=True)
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
            raise stale('Задачи или их интервалы изменились после составления расписания.')
        now = datetime.now(UTC)
        if any(slot.startAt <= now for slot in slots):
            raise stale('Время начала одного из интервалов уже прошло.')
        profile = _profile(db, owner)
        if 'workday' in snapshot and (
            profile['timezone'] != snapshot['timezone']
            or [profile['workday_start'].isoformat(), profile['workday_end'].isoformat()] != snapshot['workday']
        ):
            raise stale('Рабочие часы или часовой пояс изменились.')
        working = list(_working_intervals(window, **profile))
        previous = []
        if replacing:
            previous = _previous_intervals(db, owner, task_ids)
            selected = {str(task_id) for task_id in task_ids}
            if previous != [item for item in snapshot['previous'] if item['taskId'] in selected]:
                raise stale('Заменяемые интервалы календаря изменились.')
            if any(datetime.fromisoformat(item['startAt']) <= now for item in previous):
                raise stale('Один из заменяемых интервалов уже начался.')
        ignored = [item['id'] for item in previous]
        busy = _busy(db, owner, window.windowFrom, window.windowUntil, ignored)
        edited_durations = {}
        for slot in slots:
            if slot.durationMinutes is not None:
                if slot.taskId not in estimates or tasks[slot.taskId]['durationMinutes'] is not None:
                    raise AccountError(422, 'AI_INVALID_INTERVALS', 'Длительность, указанную ранее в задаче, меняйте в её карточке.')
                edited_durations[slot.taskId] = slot.durationMinutes
                tasks[slot.taskId]['durationMinutes'] = slot.durationMinutes
        try:
            _check_slots(slots, window, tasks, [], working)
        except ValueError:
            raise AccountError(422, 'AI_INVALID_INTERVALS', 'Проверьте длительность, дедлайны, рабочие часы и пересечения предложенных интервалов.') from None
        if any(slot.startAt < end and start < slot.endAt for slot in slots for start, end in busy):
            raise stale('Интервал конфликтует с событием, занятием или другим интервалом календаря.')
        if ignored:
            db.execute(text('DELETE FROM planner.schedule_items WHERE user_id=:owner AND id=ANY(CAST(:ids AS uuid[]))'),
                       dict(owner=owner, ids=ignored))

        titles = {task.id: task.title for task in current}
        created = []
        for slot in slots:
            if slot.taskId in edited_durations:
                db.execute(text('UPDATE planner.tasks SET duration_minutes=:duration WHERE user_id=:owner AND id=:task'),
                           dict(owner=owner, task=slot.taskId, duration=edited_durations[slot.taskId]))
            interval_id = db.scalar(text("""
                INSERT INTO planner.schedule_items (user_id, task_id, title, start_at, end_at)
                VALUES (:owner, :task, :title, :start, :end) RETURNING id
            """), dict(owner=owner, task=slot.taskId, title=titles[slot.taskId], start=slot.startAt, end=slot.endAt))
            created.append(dict(id=interval_id, taskId=slot.taskId, title=titles[slot.taskId],
                                startAt=slot.startAt, endAt=slot.endAt))
        status = 'ACCEPTED' if final_items == original_items else 'EDITED'
        return _decide(db, owner, row, status, dict(items=final_items, scheduleItems=jsonable_encoder(created)))
