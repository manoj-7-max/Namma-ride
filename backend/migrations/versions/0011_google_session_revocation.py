"""Version Google sessions so unlink invalidates previously issued API JWTs."""

import sqlalchemy as sa
from alembic import op

revision = "0011"
down_revision = "0010"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "users",
        sa.Column(
            "google_session_version", sa.Integer(), nullable=False, server_default="0"
        ),
    )


def downgrade():
    op.drop_column("users", "google_session_version")
