"""Persist password recovery and account-owned feedback."""

from alembic import op

revision = '0004'
down_revision = '0003'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE planner.password_resets (
            id uuid PRIMARY KEY,
            user_id uuid NOT NULL UNIQUE REFERENCES planner.users(id) ON DELETE CASCADE,
            code_hash text NOT NULL CHECK (code_hash ~ '^[a-f0-9]{64}$'),
            created_at timestamptz NOT NULL,
            expires_at timestamptz NOT NULL,
            attempts smallint NOT NULL DEFAULT 0 CHECK (attempts BETWEEN 0 AND 5),
            delivered boolean NOT NULL DEFAULT false,
            used_at timestamptz,
            CHECK (expires_at > created_at AND expires_at <= created_at + interval '10 minutes'),
            CHECK (used_at IS NULL OR used_at >= created_at)
        )
    """)
    op.execute("""
        CREATE TABLE planner.password_reset_limits (
            key text PRIMARY KEY CHECK (key ~ '^[a-f0-9]{64}$'),
            window_start timestamptz NOT NULL,
            count integer NOT NULL CHECK (count BETWEEN 1 AND 100),
            next_allowed timestamptz NOT NULL CHECK (next_allowed >= window_start)
        )
    """)
    op.execute('CREATE INDEX password_reset_limits_expiry_idx ON planner.password_reset_limits (window_start)')
    op.execute("""
        CREATE TABLE planner.feedback (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id uuid NOT NULL REFERENCES planner.users(id) ON DELETE CASCADE,
            subject varchar(200) NOT NULL CHECK (char_length(btrim(subject)) BETWEEN 3 AND 200),
            message text NOT NULL CHECK (char_length(btrim(message)) BETWEEN 10 AND 5000),
            created_at timestamptz NOT NULL DEFAULT now()
        )
    """)
    op.execute('CREATE INDEX feedback_owner_created_idx ON planner.feedback (user_id, created_at DESC)')
    op.execute("""
        REVOKE ALL ON planner.password_resets, planner.password_reset_limits, planner.feedback FROM PUBLIC, planner_app;
        GRANT SELECT, INSERT, UPDATE ON planner.password_resets TO planner_app;
        GRANT SELECT, INSERT, UPDATE, DELETE ON planner.password_reset_limits TO planner_app;
        GRANT SELECT, INSERT ON planner.feedback TO planner_app
    """)


def downgrade():
    op.drop_table('feedback', schema='planner')
    op.drop_table('password_reset_limits', schema='planner')
    op.drop_table('password_resets', schema='planner')
