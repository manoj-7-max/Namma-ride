"""pilot vehicle fares, disabled payments and customer ratings

Revision ID: 0006_pilot_fares_and_ratings
Revises: 0005_secure_pilot_otp
"""

import sqlalchemy as sa
from alembic import op

revision = "0006_pilot_fares_and_ratings"
down_revision = "0005_secure_pilot_otp"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "rides",
        sa.Column(
            "vehicle_category", sa.String(10), nullable=False, server_default="auto"
        ),
    )
    op.add_column(
        "rides",
        sa.Column(
            "payment_status", sa.String(10), nullable=False, server_default="disabled"
        ),
    )
    op.add_column("rides", sa.Column("customer_rating", sa.Integer(), nullable=True))
    op.add_column(
        "rides", sa.Column("customer_feedback", sa.String(500), nullable=True)
    )
    op.create_check_constraint(
        "valid_vehicle_category", "rides", "vehicle_category IN ('auto','car','bike')"
    )
    op.create_check_constraint(
        "valid_payment_status",
        "rides",
        "payment_status IN ('disabled','pending','paid','failed')",
    )
    op.create_check_constraint(
        "valid_customer_rating",
        "rides",
        "customer_rating IS NULL OR (customer_rating >= 1 AND customer_rating <= 5)",
    )


def downgrade():
    op.drop_constraint("valid_customer_rating", "rides", type_="check")
    op.drop_constraint("valid_payment_status", "rides", type_="check")
    op.drop_constraint("valid_vehicle_category", "rides", type_="check")
    op.drop_column("rides", "customer_feedback")
    op.drop_column("rides", "customer_rating")
    op.drop_column("rides", "payment_status")
    op.drop_column("rides", "vehicle_category")
