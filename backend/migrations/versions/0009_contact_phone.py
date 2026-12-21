import sqlalchemy as sa
from alembic import op

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None


def upgrade():
    for table in ("users", "otp_challenges"):
        op.add_column(table, sa.Column("contact_phone", sa.String(13)))


def downgrade():
    for table in ("otp_challenges", "users"):
        op.drop_column(table, "contact_phone")
