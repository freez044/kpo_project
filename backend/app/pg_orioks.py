"""ОРИОКС orchestration using PostgreSQL and the existing deadline calculator."""
from contextlib import contextmanager
from datetime import date, datetime, time, timedelta
from hashlib import sha256
import json
from time import monotonic
from uuid import uuid4

from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError

from app.accounts import AccountError
from app.db.repositories.orioks import OrioksRepository
from app.orioks import Connection, OrioksService, Snapshot
from app.orioks_planner import (MOSCOW, OrioksPlanner, event_keys, fetch_schedule, has_grade, invalid_schedule, is_attendance,
                               resolved_schedule, schedule_identity, semester_namespace, task_import)
from app.request_logging import logger


def json_payload(value):
    return json.dumps(value, sort_keys=True, ensure_ascii=False, separators=(',', ':'))


def resolved_state(raw, snapshot):
    schedule = raw['schedule']
    if schedule:
        schedule = resolved_schedule(snapshot, {key: value for key, value in schedule.items() if key != 'calendarSlots'})
    return {'settings': raw['settings'], 'schedule': schedule}


def calendar_lessons(schedule, snapshot, settings):
    start = date.fromisoformat(schedule['semesterStart'])
    matching_settings = settings and settings['semesterStart'] == start.isoformat()
    end = schedule['semesterEnd'] or (settings['semesterEnd'] if matching_settings else None)
    if not end:
        return []
    end = date.fromisoformat(end)
    rules = {rule['disciplineId']: rule for rule in settings['rules']} if matching_settings else {}
    matched_names = {rule['scheduleName']: rule for rule in rules.values() if rule.get('scheduleName')}
    slots = schedule.get('calendarSlots', [])
    resolved = resolved_schedule(snapshot, {**schedule, 'slots': slots})['slots']
    lessons = {}
    for slot in resolved:
        if slot.get('timeEstimated'):
            continue
        begin = time.fromisoformat(slot['start'])
        finish = time.fromisoformat(slot.get('blockEnd') or slot['end'])
        if finish <= begin:
            continue
        rule = matched_names.get(slot['scheduleName']) or rules.get(slot['disciplineId'])
        excluded = set(rule['excludedDates']) if rule and slot['laboratory'] else set()
        for week in range(slot['weekType'], (end - start).days // 7 + 1, 4):
            anchor = start + timedelta(weeks=week)
            day = anchor + timedelta(days=(slot['weekday'] - anchor.weekday()) % 7)
            if day > end or day.isoformat() in excluded:
                continue
            title = slot['scheduleName'][:200]
            start_at, end_at = (datetime.combine(day, value, MOSCOW).isoformat() for value in (begin, finish))
            identity = (title, start_at, end_at, slot['teacher'], slot['classroom'], slot['lessonType'])
            lessons[identity] = dict(title=title, discipline=title, lesson_type=slot['lessonType'][:50] or None,
                                     room=slot['classroom'][:50] or None, teacher=slot['teacher'][:200] or None,
                                     start_at=start_at, end_at=end_at)
    return list(lessons.values())


def publish_academic(db, owner, snapshot, start, raw, *, replace_calendar):
    state = resolved_state(raw, snapshot)
    settings = state['settings']
    if settings and any(rule['mode'] == 'schedule' for rule in settings['rules']):
        if not state['schedule'] or state['schedule']['semesterStart'] != settings['semesterStart']:
            state['settings'] = {**settings, 'rules': [rule for rule in settings['rules'] if rule['mode'] == 'manual']}
    if not state['settings'] and state['schedule'] and state['schedule']['semesterEnd']:
        state['settings'] = dict(semesterStart=start.isoformat(), semesterEnd=state['schedule']['semesterEnd'], rules=[])
    items = OrioksPlanner.calculate_items(snapshot, state, {}, semester_key=start.isoformat()) if state['settings'] else []
    namespace = semester_namespace(snapshot, start.isoformat())
    events = [(subject, event, key) for subject in snapshot.disciplines
              for event, key in zip(subject.events, event_keys(subject, namespace), strict=True) if not is_attendance(event)]
    assignments = []
    for index, (subject, event, key) in enumerate(events):
        item = items[index] if items else {}
        external_id = key or sha256(f'{start}:{subject.id}:{index}'.encode()).hexdigest()
        assignments.append(dict(external_id=external_id, discipline=subject.name[:200],
                                title=(event.name or event.alias or event.type)[:300], control_type=event.type[:50],
                                week=event.week, deadline=item.get('deadline'),
                                max_grade=event.max_grade if event.max_grade < 9999.995 else None, is_done=has_grade(event.current_grade)))
    # Recalculating local rules must preserve the timestamp and error of the actual external sync.
    sync_state = db.execute(text("""
        SELECT last_sync_at, last_sync_error FROM planner.orioks_connections WHERE user_id=:owner
    """), {'owner': owner}).mappings().one()
    db.execute(text('CALL planner.upsert_assignments(:owner, CAST(:items AS jsonb), true)'),
               dict(owner=owner, items=json_payload(assignments)))
    db.execute(text("""
        UPDATE planner.orioks_connections SET last_sync_at=:last_sync_at, last_sync_error=:last_sync_error
        WHERE user_id=:owner
    """), dict(owner=owner, **sync_state))
    if replace_calendar and raw['schedule']:
        lessons = calendar_lessons(raw['schedule'], snapshot, settings)
        db.execute(text("CALL planner.replace_lessons(:owner, 'ORIOKS', CAST(:lessons AS jsonb))"),
                   dict(owner=owner, lessons=json_payload(lessons)))


class PostgresOrioksService(OrioksService):
    def __init__(self, accounts, client=None):
        super().__init__(accounts, client)
        self.repo = OrioksRepository(accounts.engine)

    @contextmanager
    def operation(self, user_id):
        lease = uuid4()
        with self.repo.owner(user_id) as (db, owner):
            self.repo.take_lease(db, owner, lease)
        try:
            yield lease, monotonic() + 45
        finally:
            try:
                self.repo.release_lease(user_id, lease)
            except SQLAlchemyError:
                logger.warning('Could not release the ОРИОКС operation lease')

    def status(self, user_id):
        with self.repo.owner(user_id) as (db, owner):
            row = self.repo.connection(db, owner)
        return Connection(connected=row is not None, needsReconnect=bool(row and row['needs_reconnect']),
                          lastError=row['last_sync_error'] if row else None,
                          snapshot=Snapshot.model_validate(row['snapshot']) if row and row['snapshot'] else None)

    def open_key(self):
        settings = self.accounts.settings
        self.initialize_cipher(settings.orioks_key_path or settings.secret_path.parent / 'orioks.key')

    def connect(self, user_id, data):
        with self.operation(user_id) as (lease, deadline):
            with self.repo.owner(user_id) as (db, owner):
                if self.repo.connection(db, owner):
                    raise AccountError(409, 'ORIOKS_ALREADY_CONNECTED', 'ОРИОКС уже подключён. Используйте обновление данных.')
                self.repo.take_connect_attempt(db, owner)
            self.open_key()
            token = self.request_token(data, deadline)
            ciphertext = self.encrypt(user_id, token)
            try:
                with self.repo.owner(user_id) as (db, owner):
                    self.repo.check_lease(db, owner, lease)
                    self.repo.save_pending(db, owner, ciphertext)
            except Exception:
                try:
                    self.revoke_token(token, deadline)
                except AccountError:
                    pass
                raise
            self.refresh(user_id, lease, deadline, token, ciphertext, timetable=False)
        return self.status(user_id)

    def sync(self, user_id):
        with self.operation(user_id) as (lease, deadline):
            with self.repo.owner(user_id) as (db, owner):
                row = self.repo.connection(db, owner)
            if row is None:
                raise AccountError(409, 'ORIOKS_NOT_CONNECTED', 'Сначала подключите ОРИОКС.')
            self.open_key()
            token = self.decrypt(user_id, row['token_encrypted'])
            self.refresh(user_id, lease, deadline, token, row['token_encrypted'], timetable=True)
        return self.status(user_id)

    def refresh(self, user_id, lease, deadline, token, ciphertext, *, timetable):
        def get(path):
            return self.client.get(path, token=token, deadline=deadline)

        try:
            snapshot = self.fetch_snapshot(token, deadline)
            try:
                group, start, end = schedule_identity(get, snapshot)
                schedule = fetch_schedule(get, snapshot, group, start, end, calendar=True) if timetable else None
            except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
                raise invalid_schedule() from None
            with self.repo.owner(user_id) as (db, owner):
                self.repo.check_lease(db, owner, lease)
                previous = self.repo.connection(db, owner)
                if previous['group_id'] is not None and (previous['group_id'], previous['semester_start']) != (group, start):
                    self.repo.clear_planning(db, owner)
                self.repo.save_snapshot(db, owner, ciphertext, snapshot, group, start)
                if schedule is not None:
                    self.repo.save_planning(db, owner, 'schedule', json_payload(schedule))
                publish_academic(db, owner, snapshot, start, self.repo.planning(db, owner), replace_calendar=timetable)
        except AccountError as error:
            with self.repo.owner(user_id) as (db, owner):
                self.repo.check_lease(db, owner, lease)
                self.repo.record_error(db, owner, error)
            raise

    def disconnect(self, user_id):
        revoked = True
        with self.operation(user_id) as (lease, deadline):
            with self.repo.owner(user_id) as (db, owner):
                row = self.repo.connection(db, owner)
            if row is not None:
                try:
                    self.open_key()
                    self.revoke_token(self.decrypt(user_id, row['token_encrypted']), deadline)
                except AccountError:
                    revoked = False
                with self.repo.owner(user_id) as (db, owner):
                    self.repo.check_lease(db, owner, lease)
                    self.repo.disconnect(db, owner)
        return revoked


class PostgresOrioksPlanner:
    def __init__(self, orioks):
        self.orioks = orioks
        self.accounts = orioks.accounts
        self.repo = orioks.repo

    def context(self, db, owner):
        row = self.repo.connection(db, owner)
        if not row or not row['snapshot']:
            raise AccountError(409, 'ORIOKS_NOT_READY', 'Сначала подключите ОРИОКС и обновите учебные данные.')
        return row, Snapshot.model_validate(row['snapshot'])

    def state(self, user_id):
        with self.repo.owner(user_id) as (db, owner):
            raw = self.repo.planning(db, owner)
            if not raw['schedule']:
                return raw
            _, snapshot = self.context(db, owner)
            return resolved_state(raw, snapshot)

    def save_settings(self, user_id, settings):
        with self.repo.owner(user_id) as (db, owner):
            row, snapshot = self.context(db, owner)
            available = {subject.id for subject in snapshot.disciplines}
            if any(rule.disciplineId not in available for rule in settings.rules):
                raise AccountError(422, 'VALIDATION_ERROR', 'Правило содержит предмет, которого нет в ваших данных ОРИОКС.')
            raw = self.repo.planning(db, owner)
            names = set(raw['schedule']['scheduleNames']) if raw['schedule'] else set()
            if any(rule.mode == 'schedule' and rule.scheduleName and rule.scheduleName not in names for rule in settings.rules):
                raise AccountError(422, 'VALIDATION_ERROR', 'Название предмета не найдено в расписании ОРИОКС.')
            raw['settings'] = settings.model_dump(mode='json')
            self.repo.save_planning(db, owner, 'settings', json_payload(raw['settings']))
            publish_academic(db, owner, snapshot, row['semester_start'], raw, replace_calendar=True)
            return resolved_state(raw, snapshot)

    def import_schedule(self, user_id):
        with self.orioks.operation(user_id) as (lease, deadline):
            with self.repo.owner(user_id) as (db, owner):
                row, snapshot = self.context(db, owner)
            self.orioks.open_key()
            token = self.orioks.decrypt(user_id, row['token_encrypted'])

            def get(path):
                return self.orioks.client.get(path, token=token, deadline=deadline)

            try:
                group, start, end = schedule_identity(get, snapshot)
                if (group, start) != (row['group_id'], row['semester_start']):
                    raise AccountError(409, 'PREVIEW_CHANGED', 'Учебная группа или семестр изменились. Сначала обновите ОРИОКС.')
                schedule = fetch_schedule(get, snapshot, group, start, end, calendar=True)
            except (ValueError, TypeError, KeyError, AttributeError, OverflowError):
                raise invalid_schedule() from None
            with self.repo.owner(user_id) as (db, owner):
                self.repo.check_lease(db, owner, lease)
                self.repo.save_planning(db, owner, 'schedule', json_payload(schedule))
                raw = self.repo.planning(db, owner)
                publish_academic(db, owner, snapshot, start, raw, replace_calendar=True)
                return resolved_state(raw, snapshot)

    def preview(self, user_id):
        preview_id = uuid4()
        with self.repo.owner(user_id) as (db, owner):
            row, snapshot = self.context(db, owner)
            state = resolved_state(self.repo.planning(db, owner), snapshot)
            existing = {task['orioks_event_key']: task for task in db.execute(text("""
                SELECT id, updated_at, deadline, orioks_event_key, orioks_metadata FROM planner.tasks
                WHERE user_id=:owner AND orioks_event_key IS NOT NULL
            """), {'owner': owner}).mappings()}
            items = OrioksPlanner.calculate_items(snapshot, state, {key: str(item['id']) for key, item in existing.items()},
                                                  semester_key=row['semester_start'].isoformat())
            for item in items:
                task = existing.get(item['eventKey'])
                if task:
                    item['existingDeadline'] = task['deadline'].isoformat() if task['deadline'] else None
                    item['existingPlannedDueAt'] = task['orioks_metadata'].get('plannedDueAt')
                    item['existingTaskVersion'] = task['updated_at'].isoformat()
            db.execute(text("""
                INSERT INTO planner.orioks_previews (id, user_id, fingerprint, items, expires_at)
                VALUES (:id, :owner, :fingerprint, CAST(:items AS jsonb), clock_timestamp() + interval '15 minutes')
                ON CONFLICT (user_id) DO UPDATE SET id=EXCLUDED.id, fingerprint=EXCLUDED.fingerprint,
                    items=EXCLUDED.items, expires_at=EXCLUDED.expires_at, decision='pending', submission=NULL, result=NULL
            """), dict(id=preview_id, owner=owner, fingerprint=OrioksPlanner.fingerprint(snapshot, state), items=json_payload(items)))
        return {'previewId': str(preview_id), 'items': items, 'snapshotAt': snapshot.syncedAt, 'expiresIn': 900}

    @staticmethod
    def decision(db, owner, preview_id):
        preview = db.execute(text("""
            SELECT * FROM planner.orioks_previews WHERE user_id=:owner AND id=:id AND expires_at > clock_timestamp()
        """), dict(id=preview_id, owner=owner)).mappings().one_or_none()
        if preview is None:
            raise AccountError(409, 'PREVIEW_EXPIRED', 'Предпросмотр устарел. Рассчитайте сроки заново.')
        return preview

    def reject(self, user_id, data):
        with self.repo.owner(user_id) as (db, owner):
            preview = self.decision(db, owner, data.previewId)
            if preview['decision'] == 'applied':
                raise AccountError(409, 'PREVIEW_DECIDED', 'Импорт уже подтверждён.')
            db.execute(text("UPDATE planner.orioks_previews SET decision='rejected' WHERE user_id=:owner"), {'owner': owner})

    def apply(self, user_id, data):
        keys = list(dict.fromkeys(data.eventKeys))
        updates = set(data.updateEventKeys)
        overrides = {item.eventKey: item for item in data.overrides}
        if len(overrides) != len(data.overrides) or not (set(overrides) | updates) <= set(keys):
            raise AccountError(422, 'VALIDATION_ERROR', 'Проверьте ручные сроки и обновления выбранных мероприятий.')
        submission = sha256(json_payload({
            'keys': sorted(keys), 'updates': sorted(updates),
            'overrides': {key: item.model_dump(mode='json', exclude_unset=True) for key, item in overrides.items()},
        }).encode()).hexdigest()
        with self.repo.owner(user_id) as (db, owner):
            preview = self.decision(db, owner, data.previewId)
            if preview['decision'] == 'applied' and preview['submission'] == submission:
                return preview['result']
            if preview['decision'] != 'pending':
                raise AccountError(409, 'PREVIEW_DECIDED', 'Импорт уже подтверждён или отклонён.')
            _, snapshot = self.context(db, owner)
            state = resolved_state(self.repo.planning(db, owner), snapshot)
            if preview['fingerprint'] != OrioksPlanner.fingerprint(snapshot, state):
                raise AccountError(409, 'PREVIEW_CHANGED', 'Учебные данные или правила изменились. Рассчитайте сроки заново.')
            items = {item['eventKey']: item for item in preview['items'] if item['eventKey']}
            if any(key not in items for key in keys):
                raise AccountError(422, 'VALIDATION_ERROR', 'Выбрано неизвестное мероприятие.')
            result = self.write_tasks(db, owner, keys, updates, overrides, items, snapshot)
            db.execute(text("""
                UPDATE planner.orioks_previews SET decision='applied', submission=:submission, result=CAST(:result AS jsonb)
                WHERE user_id=:owner
            """), dict(owner=owner, submission=submission, result=json_payload(result)))
            return result

    @staticmethod
    def write_tasks(db, owner, keys, updates, overrides, items, snapshot):
        created, updated, skipped = [], [], 0
        for key in keys:
            item = items[key]
            if key not in updates and has_grade(item['grade']):
                skipped += 1
                continue
            task = db.execute(text("""
                SELECT id, updated_at FROM planner.tasks WHERE user_id=:owner AND orioks_event_key=:key FOR UPDATE
            """), dict(owner=owner, key=key)).mappings().one_or_none()
            if key in updates and (not task or str(task['id']) != item['existingTaskId'] or
                                   task['updated_at'].isoformat() != item.get('existingTaskVersion')):
                raise AccountError(409, 'PREVIEW_CHANGED', 'Задача изменилась после предпросмотра. Проверьте сроки заново.')
            if key not in updates and (task or item['existingTaskId']):
                skipped += 1
                continue
            _, deadline, metadata, description = task_import(item, overrides.get(key), snapshot)
            if task:
                db.execute(text("""
                    UPDATE planner.tasks SET deadline=CAST(:deadline AS timestamptz), orioks_metadata=CAST(:metadata AS jsonb)
                    WHERE id=:id AND user_id=:owner
                """), dict(id=task['id'], owner=owner, deadline=deadline, metadata=json_payload(metadata)))
                updated.append(str(task['id']))
            else:
                task_id = db.scalar(text("""
                    INSERT INTO planner.tasks (user_id, title, description, deadline, source, orioks_event_key, orioks_metadata)
                    VALUES (:owner, :title, :description, CAST(:deadline AS timestamptz), 'ORIOKS', :key, CAST(:metadata AS jsonb))
                    RETURNING id
                """), dict(owner=owner, title=item['title'], description=description, deadline=deadline,
                           key=key, metadata=json_payload(metadata)))
                created.append(str(task_id))
        return {'createdCount': len(created), 'updatedCount': len(updated), 'skippedCount': skipped,
                'taskIds': created, 'updatedTaskIds': updated}
