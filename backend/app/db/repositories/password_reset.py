"""PostgreSQL storage for password recovery and its shared rate limits."""
from contextlib import contextmanager

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.password_reset import LIMIT_WINDOW, rate_limited


class PostgresPasswordResetStore:
    def __init__(self, engine):
        self.engine = engine

    @contextmanager
    def transaction(self):
        with Session(self.engine) as db, db.begin():
            yield db

    def consume_limits(self, db, rules, now):
        reserve = text("""
            INSERT INTO planner.password_reset_limits AS limits (key, window_start, count, next_allowed)
            VALUES (:key, to_timestamp(:now), 1, to_timestamp(:next_allowed))
            ON CONFLICT (key) DO UPDATE SET
                window_start = CASE WHEN limits.window_start <= to_timestamp(:cutoff)
                               THEN EXCLUDED.window_start ELSE limits.window_start END,
                count = CASE WHEN limits.window_start <= to_timestamp(:cutoff)
                        THEN 1 ELSE limits.count + 1 END,
                next_allowed = CASE WHEN limits.window_start <= to_timestamp(:cutoff)
                               THEN EXCLUDED.next_allowed ELSE greatest(limits.next_allowed, EXCLUDED.next_allowed) END
            WHERE limits.window_start <= to_timestamp(:cutoff)
               OR (limits.count < :maximum AND (:cooldown = 0 OR limits.next_allowed <= to_timestamp(:now)))
            RETURNING key
        """)
        cutoff = now - LIMIT_WINDOW
        for key, maximum, cooldown in rules:
            consumed = db.scalar(reserve, dict(key=key, maximum=maximum, cooldown=cooldown, now=now, cutoff=cutoff,
                                               next_allowed=now + cooldown))
            if consumed is None:
                raise rate_limited()
        db.execute(text("""
            DELETE FROM planner.password_reset_limits
            WHERE key IN (
                SELECT key FROM planner.password_reset_limits WHERE window_start <= to_timestamp(:cutoff)
                ORDER BY window_start LIMIT 64 FOR UPDATE SKIP LOCKED
            )
        """), {'cutoff': cutoff})

    def lock_user(self, db, email):
        # Serialize issuance and confirmation with login and account deletion.
        return db.scalar(text("""
            SELECT id FROM planner.users WHERE email = CAST(:email AS citext) FOR NO KEY UPDATE
        """), {'email': email})

    def get_challenge(self, db, user_id):
        return db.execute(text("""
            SELECT id::text AS id, code_hash, EXTRACT(EPOCH FROM created_at)::float8 AS created_at,
                   EXTRACT(EPOCH FROM expires_at)::float8 AS expires_at, attempts, delivered, used_at
            FROM planner.password_resets WHERE user_id=:user_id FOR UPDATE
        """), {'user_id': user_id}).mappings().one_or_none()

    def save_challenge(self, db, user_id, challenge_id, digest, created_at, expires_at):
        db.execute(text("""
            INSERT INTO planner.password_resets (id, user_id, code_hash, created_at, expires_at)
            VALUES (:id, :owner, :digest, to_timestamp(:created), to_timestamp(:expires))
            ON CONFLICT (user_id) DO UPDATE SET id=EXCLUDED.id, code_hash=EXCLUDED.code_hash,
                created_at=EXCLUDED.created_at, expires_at=EXCLUDED.expires_at,
                attempts=0, delivered=false, used_at=NULL
        """), dict(id=challenge_id, owner=user_id, digest=digest, created=created_at, expires=expires_at))

    def finish_delivery(self, db, challenge_id, delivered, now):
        if delivered:
            db.execute(text("""
                UPDATE planner.password_resets SET delivered=true WHERE id=:id AND used_at IS NULL
            """), {'id': challenge_id})
        else:
            self.mark_used(db, challenge_id, now)

    def mark_used(self, db, challenge_id, now):
        db.execute(text("""
            UPDATE planner.password_resets SET used_at=to_timestamp(:now) WHERE id=:id AND used_at IS NULL
        """), dict(now=now, id=challenge_id))

    def record_failure(self, db, challenge_id):
        db.execute(text('UPDATE planner.password_resets SET attempts=attempts+1 WHERE id=:id'),
                   {'id': challenge_id})

    def reset_password(self, db, user_id, password_hash, now):
        db.execute(text("""
            UPDATE planner.users SET password_hash=:hash, failed_login_count=0, locked_until=NULL WHERE id=:owner
        """), dict(hash=password_hash, owner=user_id))
        db.execute(text('CALL planner.revoke_user_sessions(:owner)'), {'owner': user_id})
