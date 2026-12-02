from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "170c2da9bde2"
down_revision: str | None = "61db2754d501"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    role_enum = postgresql.ENUM(
        "CUSTOMER",
        "ADMIN",
        name="user_role",
    )

    role_enum.create(op.get_bind(), checkfirst=True)

    op.add_column(
        "users",
        sa.Column(
            "role",
            postgresql.ENUM(
                "CUSTOMER",
                "ADMIN",
                name="user_role",
                create_type=False,
            ),
            nullable=False,
            server_default="CUSTOMER",
        ),
    )

    op.alter_column("users", "role", server_default=None)


def downgrade() -> None:
    op.drop_column("users", "role")

    role_enum = postgresql.ENUM(
        "CUSTOMER",
        "ADMIN",
        name="user_role",
    )
    role_enum.drop(op.get_bind(), checkfirst=True)
