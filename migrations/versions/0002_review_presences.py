"""Presencia de autoridades revisando un evento (REV-PRESENCE).

Revision ID: 0002
Revises: 0001
Create Date: 2026-10-25 15:30:00

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = '0002'
down_revision: Union[str, Sequence[str], None] = '0001'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table('review_presences',
    sa.Column('event_id', sa.String(length=64), nullable=False),
    sa.Column('account_id', sa.String(length=64), nullable=False),
    sa.Column('actor_name', sa.String(length=200), nullable=False),
    sa.Column('started_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('last_seen_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['account_id'], ['accounts.id'], name=op.f('fk_review_presences_account_id_accounts'), ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['event_id'], ['events.id'], name=op.f('fk_review_presences_event_id_events'), ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('event_id', 'account_id', name=op.f('pk_review_presences'))
    )
    # Igual que el resto de tablas (0001): sin acceso directo desde la API de Supabase.
    if op.get_context().dialect.name == 'postgresql':
        op.execute('ALTER TABLE "review_presences" ENABLE ROW LEVEL SECURITY')


def downgrade() -> None:
    op.drop_table('review_presences')
