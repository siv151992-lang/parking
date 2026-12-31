"""booking waitlist

Revision ID: 0006
Revises: 0005
"""
from alembic import op
import sqlalchemy as sa


revision = '0006'
down_revision = '0005'
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        'booking_waitlist',
        sa.Column('id', sa.Integer(), primary_key=True),
        sa.Column('user_id', sa.Integer(), sa.ForeignKey('users.id', ondelete='CASCADE'), nullable=False),
        sa.Column('office_id', sa.Integer(), sa.ForeignKey('offices.id', ondelete='CASCADE'), nullable=False),
        sa.Column('vehicle_id', sa.Integer(), sa.ForeignKey('vehicles.id', ondelete='SET NULL')),
        sa.Column('plate_number', sa.String(20), nullable=False),
        sa.Column('vehicle_type', sa.String(16), nullable=False),
        sa.Column('visitor_name', sa.String(128)),
        sa.Column('visitor_phone', sa.String(32)),
        sa.Column('start_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('end_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('prefer_ev', sa.Boolean(), nullable=False),
        sa.Column('prefer_accessible', sa.Boolean(), nullable=False),
        sa.Column('notes', sa.String(500), nullable=False),
        sa.Column('status', sa.String(12), nullable=False),
        sa.Column('booking_id', sa.Integer(), sa.ForeignKey('slot_bookings.id', ondelete='SET NULL')),
        sa.Column('created_at', sa.DateTime(timezone=True), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index('ix_booking_waitlist_user_id', 'booking_waitlist', ['user_id'])
    op.create_index('ix_waitlist_status_office', 'booking_waitlist', ['status', 'office_id'])


def downgrade() -> None:
    op.drop_table('booking_waitlist')
