import sqlalchemy as sa
from alembic import op

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def upgrade():
    op.alter_column("rides", "status", existing_type=sa.String(12), type_=sa.String(24))


def downgrade():
    # PostgreSQL rejects narrowing if any existing status exceeds 12 characters.
    op.alter_column("rides", "status", existing_type=sa.String(24), type_=sa.String(12))
