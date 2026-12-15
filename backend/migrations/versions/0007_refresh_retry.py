"""Allow bounded retries of a refresh whose response was lost."""

from alembic import op

revision = '0007'
down_revision = '0006'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('''
        ALTER TABLE planner.sessions
        ADD COLUMN previous_refresh_token_hash text,
        ADD COLUMN refresh_retry_key_hash text,
        ADD COLUMN refresh_retry_until timestamptz
    ''')
    op.execute('''
        CREATE INDEX sessions_previous_refresh_idx ON planner.sessions (previous_refresh_token_hash)
        WHERE previous_refresh_token_hash IS NOT NULL
    ''')


def downgrade():
    op.execute('''
        ALTER TABLE planner.sessions
        DROP COLUMN previous_refresh_token_hash,
        DROP COLUMN refresh_retry_key_hash,
        DROP COLUMN refresh_retry_until
    ''')
