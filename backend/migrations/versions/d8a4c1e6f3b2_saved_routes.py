"""saved_routes: computed routes survive a restart

Revision ID: d8a4c1e6f3b2
Revises: c5f2a9d7e1b8
Create Date: 2026-12-07 22:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'd8a4c1e6f3b2'
down_revision = 'c5f2a9d7e1b8'
branch_labels = None
depends_on = None


def upgrade():
    # A new table: the running (old) backend ignores it.
    op.create_table(
        'saved_routes',
        sa.Column('key', sa.String(length=64), nullable=False),
        sa.Column('result', sa.JSON(), nullable=False),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.PrimaryKeyConstraint('key'),
    )
    with op.batch_alter_table('saved_routes', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_saved_routes_created_at'), ['created_at'], unique=False)


def downgrade():
    with op.batch_alter_table('saved_routes', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_saved_routes_created_at'))
    op.drop_table('saved_routes')
