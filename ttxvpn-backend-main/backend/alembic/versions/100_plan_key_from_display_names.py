"""Re-derive plans.name from the display names.

The plan key now follows name_en, falling back to name_ru (the same rule the
admin API applies on create and every save). This one-time step aligns
existing rows: each plan keeps its current key only when neither display name
provides one. Renaming happens in a single transaction with users.current_plan_name
rebound through one CASE statement, so key chains cannot move subscribers twice.
The unique index is dropped and re-created around the updates.

The step refuses to run while two plans would derive the same key and names
them; resolve the conflict (edit the display names) and re-run. Downgrade does
not restore the previous keys or user references; restore from a backup
instead.
"""

from collections import Counter

import sqlalchemy as sa
from alembic import op

revision = "100"
down_revision = "099"
branch_labels = None
depends_on = None

_DERIVED_KEY = (
    "COALESCE(NULLIF(trim(name_en), ''), NULLIF(trim(name_ru), ''), name)"
)


def upgrade() -> None:
    bind = op.get_bind()
    rows = bind.execute(
        sa.text(f"SELECT id, name, {_DERIVED_KEY} AS new_key FROM plans ORDER BY id")
    ).all()
    counts = Counter(row.new_key for row in rows)
    duplicates = sorted(key for key, count in counts.items() if count > 1)
    if duplicates:
        raise RuntimeError(
            "plans.name re-derivation has conflicting keys: "
            + ", ".join(repr(key) for key in duplicates)
            + ". Two plans would take the same name_en/name_ru value; fix the "
              "display names and re-run the upgrade."
        )

    renames = [(row.id, row.name, row.new_key) for row in rows if row.new_key != row.name]
    if not renames:
        return

    op.drop_index("uq_plans_name", table_name="plans")
    for plan_id, _, new_key in renames:
        bind.execute(
            sa.text("UPDATE plans SET name = :new_key WHERE id = :plan_id"),
            {"new_key": new_key, "plan_id": plan_id},
        )
    whens = " ".join(
        f"WHEN current_plan_name = :old{i} THEN :new{i}" for i in range(len(renames))
    )
    candidates = ", ".join(f":old{i}" for i in range(len(renames)))
    params = {}
    for i, (_, old_key, new_key) in enumerate(renames):
        params[f"old{i}"] = old_key
        params[f"new{i}"] = new_key
    bind.execute(
        sa.text(
            "UPDATE users SET current_plan_name = CASE "
            f"{whens} ELSE current_plan_name END "
            f"WHERE current_plan_name IN ({candidates})"
        ),
        params,
    )
    op.create_index("uq_plans_name", "plans", ["name"], unique=True)


def downgrade() -> None:
    pass
