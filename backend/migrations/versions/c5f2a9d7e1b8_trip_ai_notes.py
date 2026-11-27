"""trips.ai_notes: the AI's planning notes for a trip

Revision ID: c5f2a9d7e1b8
Revises: b3e8f1a6c2d4
Create Date: 2026-11-27 21:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'c5f2a9d7e1b8'
down_revision = 'b3e8f1a6c2d4'
branch_labels = None
depends_on = None


def upgrade():
    # A nullable column: the running (old) backend ignores it.
    with op.batch_alter_table('trips', schema=None) as batch_op:
        batch_op.add_column(sa.Column('ai_notes', sa.Text(), nullable=True))


def downgrade():
    with op.batch_alter_table('trips', schema=None) as batch_op:
        batch_op.drop_column('ai_notes')
