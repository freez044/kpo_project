"""Store the preferred daily planning window."""

from alembic import op

revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("""
        ALTER TABLE planner.users
        ADD COLUMN workday_start time NOT NULL DEFAULT '09:00',
        ADD COLUMN workday_end time NOT NULL DEFAULT '22:00',
        ADD CONSTRAINT users_workday_order CHECK (
            workday_start < workday_end
            AND workday_end < time '24:00'
            AND extract(second FROM workday_start) = 0
            AND extract(second FROM workday_end) = 0
        )
    """)


def downgrade():
    op.execute('ALTER TABLE planner.users DROP COLUMN workday_start, DROP COLUMN workday_end')
