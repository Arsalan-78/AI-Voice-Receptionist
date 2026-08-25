"""add customer_name to bookings

Revision ID: 0002_add_customer_name
Revises: 0001_initial_schema
Create Date: 2026-08-25

"""
from alembic import op
import sqlalchemy as sa

revision = '0002_add_customer_name'
down_revision = '0001_initial_schema'
branch_labels = None
depends_on = None

def upgrade() -> None:
    op.add_column('bookings', sa.Column('customer_name', sa.String(length=100), nullable=True))

def downgrade() -> None:
    op.drop_column('bookings', 'customer_name')
