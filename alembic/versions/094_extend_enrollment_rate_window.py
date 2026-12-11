"""Extend ENROLLMENT 30% commission window with no end date

Revision ID: 094
Revises: 093
Create Date: 2026-12-11 00:00:00.000000
"""
from alembic import op
import sqlalchemy as sa

revision = "094"
down_revision = "093"
branch_labels = None
depends_on = None


ENROLLMENT_TYPE_SUBQUERY = "(SELECT commission_type_id FROM commission_types WHERE code = 'ENROLLMENT')"


def upgrade() -> None:
    bind = op.get_bind()
    already_open = bind.execute(sa.text(f"""
        SELECT COUNT(*) FROM commission_rate_windows
        WHERE commission_type_id = {ENROLLMENT_TYPE_SUBQUERY}
          AND company_id IS NULL AND is_active = 1
          AND (start_year, start_month) <= (2027, 1)
          AND (end_year IS NULL OR (end_year, end_month) >= (2027, 1))
    """)).scalar()
    if already_open:
        return
    op.execute(sa.text(f"""
        UPDATE commission_rate_windows
        SET end_year = NULL, end_month = NULL
        WHERE commission_type_id = {ENROLLMENT_TYPE_SUBQUERY}
          AND company_id IS NULL AND is_active = 1
          AND end_year = 2026 AND end_month = 12
          AND rate_percent = 30.00
    """))


def downgrade() -> None:
    op.execute(sa.text(f"""
        UPDATE commission_rate_windows
        SET end_year = 2026, end_month = 12
        WHERE commission_type_id = {ENROLLMENT_TYPE_SUBQUERY}
          AND company_id IS NULL AND is_active = 1
          AND start_year = 2025 AND start_month = 11
          AND end_year IS NULL AND rate_percent = 30.00
    """))
