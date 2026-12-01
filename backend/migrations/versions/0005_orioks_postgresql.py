"""Persist ОРИОКС integration and import decisions in PostgreSQL."""

from alembic import op

revision = '0005'
down_revision = '0004'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TYPE planner.task_source ADD VALUE 'ORIOKS'")
    op.execute("""
        ALTER TABLE planner.orioks_connections
            ADD COLUMN snapshot jsonb CHECK (jsonb_typeof(snapshot) = 'object'),
            ADD COLUMN needs_reconnect boolean NOT NULL DEFAULT false;

        CREATE TABLE planner.orioks_pending_connections (
            user_id uuid PRIMARY KEY REFERENCES planner.users(id) ON DELETE CASCADE,
            token_encrypted bytea NOT NULL CHECK (octet_length(token_encrypted) = 60),
            needs_reconnect boolean NOT NULL DEFAULT false,
            last_sync_error varchar(500)
        );
        CREATE TABLE planner.orioks_operations (
            user_id uuid PRIMARY KEY REFERENCES planner.users(id) ON DELETE CASCADE,
            lease_id uuid,
            lease_until timestamptz,
            window_start timestamptz,
            attempts smallint NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 5),
            CHECK ((lease_id IS NULL) = (lease_until IS NULL)),
            CHECK ((window_start IS NULL) = (attempts = 0))
        );
        CREATE TABLE planner.orioks_planning (
            user_id uuid PRIMARY KEY REFERENCES planner.orioks_connections(user_id) ON DELETE CASCADE,
            settings jsonb CHECK (jsonb_typeof(settings) = 'object'),
            schedule jsonb CHECK (jsonb_typeof(schedule) = 'object'),
            CHECK (settings IS NOT NULL OR schedule IS NOT NULL)
        );
        CREATE TABLE planner.orioks_previews (
            user_id uuid PRIMARY KEY REFERENCES planner.orioks_connections(user_id) ON DELETE CASCADE,
            id uuid NOT NULL UNIQUE,
            fingerprint text NOT NULL CHECK (fingerprint ~ '^[a-f0-9]{64}$'),
            items jsonb NOT NULL CHECK (jsonb_typeof(items) = 'array'),
            expires_at timestamptz NOT NULL,
            decision text NOT NULL DEFAULT 'pending' CHECK (decision IN ('pending', 'applied', 'rejected')),
            submission text CHECK (submission ~ '^[a-f0-9]{64}$'),
            result jsonb CHECK (jsonb_typeof(result) = 'object'),
            CHECK ((decision = 'applied') = (submission IS NOT NULL AND result IS NOT NULL)),
            CHECK ((submission IS NULL) = (result IS NULL))
        );
        ALTER TABLE planner.tasks ADD COLUMN orioks_event_key varchar(64), ADD COLUMN orioks_metadata jsonb;
        ALTER TABLE planner.tasks ADD CONSTRAINT tasks_orioks_origin_check CHECK (
            ((source::text = 'ORIOKS') = (orioks_event_key IS NOT NULL AND orioks_metadata IS NOT NULL))
            AND ((orioks_event_key IS NULL) = (orioks_metadata IS NULL))
            AND (orioks_event_key IS NULL OR orioks_event_key ~ '^[a-f0-9]{64}$')
            AND (orioks_metadata IS NULL OR jsonb_typeof(orioks_metadata) = 'object')
        );
        CREATE UNIQUE INDEX tasks_orioks_event_key ON planner.tasks (user_id, orioks_event_key)
            WHERE orioks_event_key IS NOT NULL;

        REVOKE ALL ON planner.orioks_pending_connections, planner.orioks_operations,
            planner.orioks_planning, planner.orioks_previews FROM PUBLIC, planner_app;
        GRANT SELECT, INSERT, UPDATE, DELETE ON planner.orioks_pending_connections, planner.orioks_planning TO planner_app;
        GRANT SELECT, INSERT, UPDATE ON planner.orioks_operations, planner.orioks_previews TO planner_app;
    """)


def downgrade():
    op.execute("""
        DROP TABLE planner.orioks_previews, planner.orioks_planning, planner.orioks_operations, planner.orioks_pending_connections;
        ALTER TABLE planner.orioks_connections DROP COLUMN snapshot, DROP COLUMN needs_reconnect;
        ALTER TABLE planner.tasks DROP CONSTRAINT tasks_orioks_origin_check,
            DROP COLUMN orioks_event_key, DROP COLUMN orioks_metadata, ALTER COLUMN source DROP DEFAULT;
        DROP VIEW analytics.tasks;
        ALTER TYPE planner.task_source RENAME TO task_source_with_orioks;
        CREATE TYPE planner.task_source AS ENUM ('MANUAL', 'AI');
        ALTER TABLE planner.tasks ALTER COLUMN source TYPE planner.task_source
            USING (CASE WHEN source::text = 'ORIOKS' THEN 'MANUAL' ELSE source::text END)::planner.task_source;
        ALTER TABLE planner.tasks ALTER COLUMN source SET DEFAULT 'MANUAL';
        DROP TYPE planner.task_source_with_orioks;
        CREATE VIEW analytics.tasks AS
            SELECT id, user_id, goal_id, category_id, status, priority, source,
                   deadline, duration_minutes, sort_order, completed_at, created_at, updated_at,
                   planner.task_is_overdue(deadline, status) AS is_overdue
            FROM planner.tasks;
        GRANT SELECT ON analytics.tasks TO planner_analyst;
    """)
