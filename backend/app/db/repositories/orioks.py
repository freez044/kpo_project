"""Account-scoped transactions for the PostgreSQL ОРИОКС adapter."""
from contextlib import contextmanager
from uuid import UUID

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.accounts import AccountError
from app.routers.sync import lock_planner


class OrioksRepository:
    def __init__(self, engine):
        self.engine = engine

    @contextmanager
    def owner(self, user_id):
        owner = UUID(user_id)
        with Session(self.engine) as db, db.begin():
            lock_planner(db, owner)
            yield db, owner

    @staticmethod
    def connection(db, owner):
        return db.execute(text("""
            SELECT token_encrypted, snapshot, group_id, semester_start, needs_reconnect, last_sync_error
                FROM planner.orioks_connections WHERE user_id=:owner
            UNION ALL
            SELECT token_encrypted, NULL, NULL, NULL, needs_reconnect, last_sync_error
                FROM planner.orioks_pending_connections WHERE user_id=:owner
            LIMIT 1
        """), {'owner': owner}).mappings().one_or_none()

    @staticmethod
    def take_lease(db, owner, lease):
        granted = db.scalar(text("""
            INSERT INTO planner.orioks_operations AS ops (user_id, lease_id, lease_until)
            VALUES (:owner, :lease, clock_timestamp() + interval '70 seconds')
            ON CONFLICT (user_id) DO UPDATE SET lease_id=EXCLUDED.lease_id, lease_until=EXCLUDED.lease_until
            WHERE ops.lease_until IS NULL OR ops.lease_until <= clock_timestamp()
            RETURNING lease_id
        """), dict(owner=owner, lease=lease))
        if granted is None:
            raise AccountError(409, 'ORIOKS_BUSY', 'Обновление ОРИОКС уже выполняется. Подождите немного.')

    @staticmethod
    def check_lease(db, owner, lease):
        if not db.scalar(text("""
            SELECT true FROM planner.orioks_operations
            WHERE user_id=:owner AND lease_id=:lease AND lease_until > clock_timestamp()
        """), dict(owner=owner, lease=lease)):
            raise AccountError(409, 'ORIOKS_BUSY', 'Операция ОРИОКС устарела. Повторите запрос.')

    def release_lease(self, user_id, lease):
        with Session(self.engine) as db, db.begin():
            db.execute(text("""
                UPDATE planner.orioks_operations SET lease_id=NULL, lease_until=NULL
                WHERE user_id=:owner AND lease_id=:lease
            """), dict(owner=UUID(user_id), lease=lease))

    @staticmethod
    def take_connect_attempt(db, owner):
        attempts = db.scalar(text("""
            UPDATE planner.orioks_operations
            SET attempts=CASE WHEN window_start > clock_timestamp() - interval '15 minutes' THEN attempts+1 ELSE 1 END,
                window_start=CASE WHEN window_start > clock_timestamp() - interval '15 minutes' THEN window_start ELSE clock_timestamp() END
            WHERE user_id=:owner AND (attempts<5 OR window_start <= clock_timestamp() - interval '15 minutes')
            RETURNING attempts
        """), {'owner': owner})
        if attempts is None:
            raise AccountError(429, 'TOO_MANY_ATTEMPTS', 'Слишком много попыток подключения. Повторите через 15 минут.')

    @staticmethod
    def save_pending(db, owner, ciphertext):
        db.execute(text('INSERT INTO planner.orioks_pending_connections (user_id, token_encrypted) VALUES (:owner, :token)'),
                   dict(owner=owner, token=ciphertext))

    @staticmethod
    def save_snapshot(db, owner, ciphertext, snapshot, group, start):
        db.execute(text("""
            INSERT INTO planner.orioks_connections (user_id, token_encrypted, group_id, semester_start, snapshot, last_sync_at)
            VALUES (:owner, :token, :group, :start, CAST(:snapshot AS jsonb), :synced_at)
            ON CONFLICT (user_id) DO UPDATE SET group_id=EXCLUDED.group_id, semester_start=EXCLUDED.semester_start,
                snapshot=EXCLUDED.snapshot, last_sync_at=EXCLUDED.last_sync_at, needs_reconnect=false, last_sync_error=NULL
        """), dict(owner=owner, token=ciphertext, group=group, start=start, snapshot=snapshot.model_dump_json(),
                   synced_at=snapshot.syncedAt))
        db.execute(text('DELETE FROM planner.orioks_pending_connections WHERE user_id=:owner'), {'owner': owner})
        db.execute(text('UPDATE planner.users SET study_group=:group WHERE id=:owner'),
                   dict(owner=owner, group=snapshot.student.group[:50].strip()))

    @staticmethod
    def record_error(db, owner, error):
        for table in ('orioks_connections', 'orioks_pending_connections'):
            db.execute(text(f"""UPDATE planner.{table}
                SET last_sync_error=:message, needs_reconnect=needs_reconnect OR :auth WHERE user_id=:owner
            """), dict(owner=owner, message=error.message[:500], auth=error.code == 'ORIOKS_AUTH_FAILED'))

    @staticmethod
    def clear_planning(db, owner):
        db.execute(text('DELETE FROM planner.orioks_planning WHERE user_id=:owner'), {'owner': owner})

    @staticmethod
    def disconnect(db, owner):
        db.execute(text("CALL planner.replace_lessons(:owner, 'ORIOKS', '[]'::jsonb)"), {'owner': owner})
        db.execute(text('DELETE FROM planner.academic_assignments WHERE user_id=:owner'), {'owner': owner})
        for table in ('orioks_connections', 'orioks_pending_connections'):
            db.execute(text(f'DELETE FROM planner.{table} WHERE user_id=:owner'), {'owner': owner})

    @staticmethod
    def planning(db, owner):
        row = db.execute(text('SELECT settings, schedule FROM planner.orioks_planning WHERE user_id=:owner'),
                         {'owner': owner}).mappings().one_or_none()
        return dict(row) if row else {'settings': None, 'schedule': None}

    @staticmethod
    def save_planning(db, owner, column, payload):
        if column not in {'settings', 'schedule'}:
            raise ValueError('Unknown planning field')
        db.execute(text(f"""
            INSERT INTO planner.orioks_planning (user_id, {column}) VALUES (:owner, CAST(:payload AS jsonb))
            ON CONFLICT (user_id) DO UPDATE SET {column}=EXCLUDED.{column}
        """), dict(owner=owner, payload=payload))
