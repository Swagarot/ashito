"""AI agent: sessions, steps, change log; ai_session_id on what it can make

Revision ID: b3e8f1a6c2d4
Revises: a7d2e5f8c9b1
Create Date: 2026-11-27 18:00:00.000000

"""
from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision = 'b3e8f1a6c2d4'
down_revision = 'a7d2e5f8c9b1'
branch_labels = None
depends_on = None

# Rows the AI can create carry the session that made them (null = a person).
MARKED = ('trips', 'days', 'stops', 'saved_places', 'expenses', 'checklist_items', 'lodgings')


def upgrade():
    op.create_table('ai_sessions',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('user_id', sa.Uuid(), nullable=False),
    sa.Column('trip_id', sa.Uuid(), nullable=True),
    sa.Column('status', sa.String(length=16), nullable=False),
    sa.Column('cancel_requested', sa.Boolean(), server_default='false', nullable=False),
    sa.Column('pending', sa.JSON(), nullable=True),
    sa.Column('error', sa.Text(), nullable=True),
    sa.Column('provider', sa.String(length=32), nullable=False),
    sa.Column('model', sa.String(length=200), nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['trip_id'], ['trips.id'], ondelete='CASCADE'),
    sa.ForeignKeyConstraint(['user_id'], ['users.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('ai_sessions', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_ai_sessions_trip_id'), ['trip_id'], unique=False)
        batch_op.create_index(batch_op.f('ix_ai_sessions_user_id'), ['user_id'], unique=False)

    op.create_table('ai_steps',
    sa.Column('id', sa.Uuid(), nullable=False),
    sa.Column('session_id', sa.Uuid(), nullable=False),
    sa.Column('seq', sa.Integer(), nullable=False),
    sa.Column('role', sa.String(length=16), nullable=False),
    sa.Column('message', sa.JSON(), nullable=False),
    sa.Column('summary', sa.String(length=500), nullable=True),
    sa.Column('changed', sa.Boolean(), server_default='false', nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['session_id'], ['ai_sessions.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('session_id', 'seq')
    )
    with op.batch_alter_table('ai_steps', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_ai_steps_session_id'), ['session_id'], unique=False)

    op.create_table('ai_changes',
    sa.Column('id', sa.Integer(), autoincrement=True, nullable=False),
    sa.Column('session_id', sa.Uuid(), nullable=False),
    sa.Column('table', sa.String(length=32), nullable=False),
    sa.Column('row_id', sa.Uuid(), nullable=False),
    sa.Column('before', sa.JSON(), nullable=True),
    sa.Column('after_updated_at', sa.DateTime(timezone=True), nullable=False),
    sa.Column('undone', sa.Boolean(), server_default='false', nullable=False),
    sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
    sa.ForeignKeyConstraint(['session_id'], ['ai_sessions.id'], ondelete='CASCADE'),
    sa.PrimaryKeyConstraint('id')
    )
    with op.batch_alter_table('ai_changes', schema=None) as batch_op:
        batch_op.create_index(batch_op.f('ix_ai_changes_session_id'), ['session_id'], unique=False)

    # Nullable columns only: the running (old) backend ignores them.
    for table in MARKED:
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.add_column(sa.Column('ai_session_id', sa.Uuid(), nullable=True))


def downgrade():
    for table in MARKED:
        with op.batch_alter_table(table, schema=None) as batch_op:
            batch_op.drop_column('ai_session_id')
    with op.batch_alter_table('ai_changes', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_ai_changes_session_id'))
    op.drop_table('ai_changes')
    with op.batch_alter_table('ai_steps', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_ai_steps_session_id'))
    op.drop_table('ai_steps')
    with op.batch_alter_table('ai_sessions', schema=None) as batch_op:
        batch_op.drop_index(batch_op.f('ix_ai_sessions_user_id'))
        batch_op.drop_index(batch_op.f('ix_ai_sessions_trip_id'))
    op.drop_table('ai_sessions')
