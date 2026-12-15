"""Optionally store attachments with their metadata on ephemeral hosts."""

from alembic import op

revision = '0008'
down_revision = '0007'
branch_labels = None
depends_on = None


def upgrade():
    op.execute('''ALTER TABLE planner.file_attachments ADD COLUMN content bytea
                  CHECK (content IS NULL OR octet_length(content) = size_bytes)''')


def downgrade():
    op.execute("""DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM planner.file_attachments WHERE content IS NOT NULL) THEN
                RAISE EXCEPTION 'Move attachment data out of PostgreSQL before downgrading';
            END IF;
        END $$""")
    op.execute('ALTER TABLE planner.file_attachments DROP COLUMN content')
