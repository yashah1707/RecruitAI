"""what an opening's interview panel sees, where it differs from the university's; asking a candidate for details

Revision ID: 0021
Revises: 0020
Create Date: 2026-11-26 22:00:00
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


revision: str = '0021'
down_revision: Union[str, None] = '0020'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    with op.batch_alter_table('job_openings', schema=None) as batch_op:
        batch_op.add_column(sa.Column('panel_view', sa.JSON(), nullable=True))
    with op.batch_alter_table('applications', schema=None) as batch_op:
        batch_op.add_column(sa.Column('details_requested_at', sa.DateTime(timezone=True), nullable=True))


def downgrade() -> None:
    with op.batch_alter_table('applications', schema=None) as batch_op:
        batch_op.drop_column('details_requested_at')
    with op.batch_alter_table('job_openings', schema=None) as batch_op:
        batch_op.drop_column('panel_view')
