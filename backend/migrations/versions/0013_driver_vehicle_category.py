"""Require an admin-verified category for future driver dispatch."""

import sqlalchemy as sa
from alembic import op

revision = "0013"
down_revision = "0012"
branch_labels = None
depends_on = None


def upgrade():
    # Existing registrations remain intact. Never infer category from a number.
    op.add_column("users", sa.Column("vehicle_category", sa.String(4), nullable=True))
    op.create_check_constraint(
        "valid_driver_vehicle_category",
        "users",
        "vehicle_category IS NULL OR vehicle_category IN ('auto','car')",
    )


def downgrade():
    op.drop_constraint("valid_driver_vehicle_category", "users", type_="check")
    op.drop_column("users", "vehicle_category")
