"""Миграции: схема создаётся, откатывается и совпадает с моделями."""

from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from sqlalchemy import Engine, inspect, text
from tests.conftest import PASSWORD_HASH, run_alembic

from app.db.autogenerate import include_name
from app.db.models import Base

ALL_TABLES = {
    'users', 'sessions', 'orioks_connections', 'categories', 'goals', 'tasks',
    'file_attachments', 'file_deletion_queue', 'calendar_events', 'schedule_items',
    'academic_lessons', 'academic_assignments', 'ai_proposals', 'notes',
    'password_resets', 'password_reset_limits', 'feedback',
    'orioks_pending_connections', 'orioks_operations', 'orioks_planning', 'orioks_previews',
}


def test_tc_pgm_01_upgrade_creates_all_tables(engine: Engine):
    """TC-PGM-01 | вне действующего SQLite-пути | Миграция PostgreSQL создаёт полный состав таблиц."""
    assert set(inspect(engine).get_table_names(schema='planner')) == ALL_TABLES


def test_tc_pgm_02_upgrade_records_revision(engine: Engine):
    """TC-PGM-02 | вне действующего SQLite-пути | Миграция PostgreSQL записывает номер ревизии."""
    with engine.connect() as connection:
        assert connection.scalar(text('SELECT version_num FROM alembic_version')) == '0006'


def test_tc_pgm_03_models_match_database(engine: Engine):
    """TC-PGM-03 | вне действующего SQLite-пути | ORM соответствует схеме PostgreSQL без лишних изменений."""
    with engine.connect() as connection:
        context = MigrationContext.configure(
            connection,
            opts={'include_schemas': True, 'include_name': include_name, 'compare_type': True},
        )
        assert compare_metadata(context, Base.metadata) == []


def test_tc_pgm_04_downgrade_and_upgrade_again(engine: Engine):
    """TC-PGM-04 | вне действующего SQLite-пути | Откат и повторная установка PostgreSQL воспроизводимы."""
    run_alembic(engine, 'downgrade', 'base')
    try:
        with engine.connect() as connection:
            schemas = connection.scalars(
                text("SELECT nspname FROM pg_namespace WHERE nspname IN ('planner', 'analytics')")
            ).all()
        assert schemas == []
    finally:
        run_alembic(engine, 'upgrade', 'head')   # повторная установка: роли уже есть
    assert set(inspect(engine).get_table_names(schema='planner')) == ALL_TABLES


def test_existing_account_and_task_survive_workday_migration(engine: Engine):
    run_alembic(engine, 'downgrade', '0005')
    owner = None
    try:
        with engine.begin() as connection:
            owner = connection.scalar(text("""
                INSERT INTO planner.users (email, password_hash, first_name, last_name)
                VALUES ('migration-workday@example.org', :hash, 'Existing', 'Planner') RETURNING id
            """), {'hash': PASSWORD_HASH})
            task_id = connection.scalar(text("""
                INSERT INTO planner.tasks (user_id, title, duration_minutes)
                VALUES (:owner, 'Existing task', 45) RETURNING id
            """), {'owner': owner})
        run_alembic(engine, 'upgrade', 'head')
        with engine.connect() as connection:
            profile = connection.execute(text("""
                SELECT status::text, duration_minutes, workday_start::text, workday_end::text
                FROM planner.users JOIN planner.tasks ON tasks.user_id=users.id WHERE tasks.id=:task
            """), {'task': task_id}).one()
            assert tuple(profile) == ('BACKLOG', 45, '09:00:00', '22:00:00')
    finally:
        run_alembic(engine, 'upgrade', 'head')
        if owner:
            with engine.begin() as connection:
                connection.execute(text('DELETE FROM planner.users WHERE id=:owner'), {'owner': owner})
