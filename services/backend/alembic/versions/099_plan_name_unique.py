"""Make plans.name unique.

Plan-drift and gap-fill sync resolve plans by name through
`users.current_plan_name`; duplicate names crashed those steps with
`MultipleResultsFound` and silently stalled drift repair for every later
user. The unique index closes the gap opened by migration 057.

The upgrade refuses to run while duplicates remain and names them, because
which row to keep is an operator decision (see docs/operations.md): archive
or delete the spare plans, or rename the stale row, then re-run the upgrade.
"""

import sqlalchemy as sa
from alembic import op

revision = "099"
down_revision = "098"
branch_labels = None
depends_on = None


def upgrade() -> None:
    duplicates = op.get_bind().execute(
        sa.text("SELECT name FROM plans GROUP BY name HAVING count(*) > 1 ORDER BY name")
    ).scalars().all()
    if duplicates:
        raise RuntimeError(
            "plans.name must be unique; duplicate names remain: "
            + ", ".join(repr(name) for name in duplicates)
            + ". Keep one plan per name (archive or delete the spare rows, or "
              "rename the stale one) and re-run the upgrade; see docs/operations.md."
        )
    op.create_index("uq_plans_name", "plans", ["name"], unique=True)
    op.drop_index("ix_plans_name", table_name="plans")


def downgrade() -> None:
    op.create_index("ix_plans_name", "plans", ["name"])
    op.drop_index("uq_plans_name", table_name="plans")
