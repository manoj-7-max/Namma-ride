import sqlalchemy as sa
from alembic import op

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def upgrade():
    op.alter_column("users", "phone", nullable=True)
    op.alter_column("otp_challenges", "phone", nullable=True)
    op.add_column("otp_challenges", sa.Column("email", sa.String(254)))
    op.create_index("ix_otp_challenges_email", "otp_challenges", ["email"])
    op.add_column("users", sa.Column("email", sa.String(254), nullable=True))
    op.create_unique_constraint("uq_users_email", "users", ["email"])


def downgrade():
    # Restoring NOT NULL fails safely if email-only records still exist.
    op.alter_column("users", "phone", nullable=False)
    op.alter_column("otp_challenges", "phone", nullable=False)
    op.drop_index("ix_otp_challenges_email", table_name="otp_challenges")
    op.drop_column("otp_challenges", "email")
    op.drop_constraint("uq_users_email", "users", type_="unique")
    op.drop_column("users", "email")
