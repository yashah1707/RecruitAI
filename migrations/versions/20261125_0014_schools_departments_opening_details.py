"""closing schools and departments; optional opening details; cancelling an opening

Revision ID: 0014
Revises: 0013
Create Date: 2026-11-25 18:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0014'
down_revision: Union[str, None] = '0013'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('schools', schema=None) as batch_op:
        batch_op.add_column(sa.Column('closed_at', sa.DateTime(timezone=True), nullable=True))
    with op.batch_alter_table('departments', schema=None) as batch_op:
        batch_op.add_column(sa.Column('closed_at', sa.DateTime(timezone=True), nullable=True))
    with op.batch_alter_table('job_openings', schema=None) as batch_op:
        batch_op.add_column(sa.Column('cancel_reason', sa.String(length=300), nullable=True))
        batch_op.add_column(sa.Column('description', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('specialisation', sa.String(length=200), nullable=True))
        batch_op.add_column(sa.Column('pay_level', sa.String(length=120), nullable=True))
        batch_op.add_column(sa.Column('requirements', sa.Text(), nullable=True))
        batch_op.add_column(sa.Column('posts', sa.Integer(), nullable=True))
        batch_op.add_column(sa.Column('reserved_posts', sa.JSON(), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('job_openings', schema=None) as batch_op:
        for column in ('reserved_posts', 'posts', 'requirements', 'pay_level', 'specialisation', 'description',
                       'cancel_reason'):
            batch_op.drop_column(column)
    with op.batch_alter_table('departments', schema=None) as batch_op:
        batch_op.drop_column('closed_at')
    with op.batch_alter_table('schools', schema=None) as batch_op:
        batch_op.drop_column('closed_at')
