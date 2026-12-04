"""interview length; the marking scheme as a setting, copied to each opening

Revision ID: 0016
Revises: 0015
Create Date: 2026-11-25 23:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0016'
down_revision: Union[str, None] = '0015'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('interviews', schema=None) as batch_op:
        batch_op.add_column(sa.Column('duration_minutes', sa.Integer(), server_default='30', nullable=False))
    with op.batch_alter_table('job_openings', schema=None) as batch_op:
        batch_op.add_column(sa.Column('marking_scheme', sa.JSON(), nullable=True))
    op.create_table('interview_criteria',
    sa.Column('id', sa.Integer(), nullable=False),
    sa.Column('key', sa.String(length=30), nullable=False),
    sa.Column('label', sa.String(length=60), nullable=False),
    sa.Column('max_marks', sa.Integer(), nullable=False),
    sa.Column('position', sa.Integer(), nullable=False),
    sa.PrimaryKeyConstraint('id'),
    sa.UniqueConstraint('key')
    )


def downgrade() -> None:
    op.drop_table('interview_criteria')
    with op.batch_alter_table('job_openings', schema=None) as batch_op:
        batch_op.drop_column('marking_scheme')
    with op.batch_alter_table('interviews', schema=None) as batch_op:
        batch_op.drop_column('duration_minutes')
