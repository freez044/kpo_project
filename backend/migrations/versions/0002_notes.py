"""Add independent planner notes."""

from alembic import op

revision = '0002'
down_revision = '0001'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        CREATE TABLE planner.notes (
            id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id uuid NOT NULL REFERENCES planner.users(id) ON DELETE CASCADE,
            title varchar(200) NOT NULL CHECK (btrim(title) <> ''),
            body text NOT NULL DEFAULT '' CHECK (char_length(body) <= 10000),
            created_at timestamptz NOT NULL DEFAULT now(),
            updated_at timestamptz NOT NULL DEFAULT now()
        )
    """)
    op.execute('CREATE INDEX notes_owner_updated_idx ON planner.notes (user_id, updated_at DESC)')
    op.execute('GRANT SELECT, INSERT, UPDATE, DELETE ON planner.notes TO planner_app')


def downgrade():
    op.drop_table('notes', schema='planner')

