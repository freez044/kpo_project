"""Store idempotent schedule proposals in the existing proposal table."""

from alembic import op

revision = '0003'
down_revision = '0002'
branch_labels = None
depends_on = None


def upgrade():
    op.execute("ALTER TYPE planner.proposal_kind ADD VALUE 'SCHEDULE'")
    op.execute('ALTER TABLE planner.ai_proposals ADD COLUMN schedule_key varchar(160)')
    op.execute("""
        ALTER TABLE planner.ai_proposals ADD CONSTRAINT ai_proposal_schedule_key
            CHECK ((kind::text = 'SCHEDULE') = (schedule_key IS NOT NULL))
    """)
    op.execute("""
        CREATE UNIQUE INDEX ai_proposals_schedule_key_idx
            ON planner.ai_proposals (user_id, schedule_key) WHERE schedule_key IS NOT NULL
    """)


def downgrade():
    op.execute("DELETE FROM planner.ai_proposals WHERE kind = 'SCHEDULE'")
    op.execute('DROP VIEW analytics.ai_proposals')
    op.execute('ALTER TABLE planner.ai_proposals DROP CONSTRAINT ai_proposal_schedule_key')
    op.execute('ALTER TABLE planner.ai_proposals DROP COLUMN schedule_key')
    op.execute('ALTER TABLE planner.ai_proposals DROP CONSTRAINT ai_proposals_goal_only_for_decompose')
    op.execute('ALTER TYPE planner.proposal_kind RENAME TO proposal_kind_with_schedule')
    op.execute("CREATE TYPE planner.proposal_kind AS ENUM ('COMMAND', 'DECOMPOSE')")
    op.execute("""
        ALTER TABLE planner.ai_proposals ALTER COLUMN kind TYPE planner.proposal_kind
            USING kind::text::planner.proposal_kind
    """)
    op.execute("""
        ALTER TABLE planner.ai_proposals ADD CONSTRAINT ai_proposals_goal_only_for_decompose
            CHECK (goal_id IS NULL OR kind = 'DECOMPOSE')
    """)
    op.execute('DROP TYPE planner.proposal_kind_with_schedule')
    op.execute("""
        CREATE VIEW analytics.ai_proposals AS
        SELECT id, user_id, goal_id, kind, status, model, latency_ms, created_at, decided_at,
               jsonb_array_length(coalesce(response_data -> 'tasks', '[]')) AS suggested_tasks,
               jsonb_array_length(coalesce(final_data    -> 'tasks', '[]')) AS confirmed_tasks
        FROM planner.ai_proposals
    """)
    op.execute('GRANT SELECT ON analytics.ai_proposals TO planner_analyst')
