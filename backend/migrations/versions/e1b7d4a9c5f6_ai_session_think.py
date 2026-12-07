"""ai_sessions.think: thinking on or off per chat

Revision ID: e1b7d4a9c5f6
Revises: d8a4c1e6f3b2
Create Date: 2026-12-07 23:30:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'e1b7d4a9c5f6'
down_revision = 'd8a4c1e6f3b2'
branch_labels = None
depends_on = None


def upgrade():
    # A nullable column: the running (old) backend ignores it.
    with op.batch_alter_table('ai_sessions', schema=None) as batch_op:
        batch_op.add_column(sa.Column('think', sa.Boolean(), nullable=True))


def downgrade():
    with op.batch_alter_table('ai_sessions', schema=None) as batch_op:
        batch_op.drop_column('think')
