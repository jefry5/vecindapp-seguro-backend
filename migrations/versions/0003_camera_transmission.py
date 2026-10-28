"""Conexión de la cámara y estado de la transmisión desde la app.

Revision ID: 0003
Revises: 0002
Create Date: 2026-10-28 10:00:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0003'
down_revision: Union[str, Sequence[str], None] = '0002'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('cameras') as batch:
        batch.add_column(sa.Column('stream_host', sa.String(length=255), nullable=True))
        batch.add_column(sa.Column('stream_port', sa.Integer(), nullable=True))
        batch.add_column(sa.Column('stream_path', sa.String(length=255), nullable=True))
        batch.add_column(sa.Column('stream_username', sa.String(length=100), nullable=True))
        batch.add_column(
            sa.Column(
                'transmission_status',
                sa.String(length=10),
                nullable=False,
                server_default='active',
            )
        )
        batch.create_check_constraint(
            op.f('ck_cameras_transmission_status_valid'),
            "transmission_status IN ('active', 'paused')",
        )


def downgrade() -> None:
    with op.batch_alter_table('cameras') as batch:
        batch.drop_constraint(op.f('ck_cameras_transmission_status_valid'), type_='check')
        batch.drop_column('transmission_status')
        batch.drop_column('stream_username')
        batch.drop_column('stream_path')
        batch.drop_column('stream_port')
        batch.drop_column('stream_host')
