"""Dedupe settlements and unique them by user, type, and date.

Revision ID: 095
Revises: 094
Create Date: 2026-12-17 00:00:00.000000
"""
from __future__ import annotations

import math
from collections import defaultdict

from alembic import op
import sqlalchemy as sa

revision = "095"
down_revision = "094"
branch_labels = None
depends_on = None

OLD_UNIQUE = "uq_settlements_user_company_type_date"
NEW_UNIQUE = "uq_settlements_user_type_date"


def _round_down_to_tens(amount: float | int) -> int:
    if amount <= 0:
        return 0
    return int(math.floor(float(amount) / 10) * 10)


def _taxes(income: int) -> tuple[int, int, int]:
    deducted_tax = _round_down_to_tens(income * 0.03)
    deducted_local_tax = _round_down_to_tens(deducted_tax * 0.10)
    return deducted_tax, deducted_local_tax, income - deducted_tax - deducted_local_tax


def _constraint_names(inspector, table_name: str) -> set[str]:
    names = {item.get("name") for item in inspector.get_unique_constraints(table_name)}
    names.update(item.get("name") for item in inspector.get_indexes(table_name) if item.get("unique"))
    return {name for name in names if name}


def upgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "settlements" not in inspector.get_table_names():
        return

    users = {
        int(row.user_id): int(row.company_id)
        for row in bind.execute(sa.text("SELECT user_id, company_id FROM users")).mappings()
        if row.user_id is not None and row.company_id is not None
    }
    settlements = bind.execute(sa.text("""
        SELECT settlement_id, user_id, company_id, settlement_type, settlement_date
        FROM settlements
    """)).mappings().all()

    groups: dict[tuple, list] = defaultdict(list)
    for row in settlements:
        groups[(row["user_id"], row["settlement_type"], row["settlement_date"])].append(row)

    delete_ids: list[int] = []
    affected_user_ids: set[int] = set()
    for (user_id, _settlement_type, _settlement_date), rows in groups.items():
        if len(rows) < 2 and (
            users.get(int(user_id)) is None
            or int(rows[0]["company_id"]) == users[int(user_id)]
        ):
            continue
        current_company_id = users.get(int(user_id))
        preferred = [
            row for row in rows
            if current_company_id is not None and int(row["company_id"]) == current_company_id
        ]
        keeper = max(preferred or rows, key=lambda row: int(row["settlement_id"]))
        for row in rows:
            if int(row["settlement_id"]) != int(keeper["settlement_id"]):
                delete_ids.append(int(row["settlement_id"]))
                affected_user_ids.add(int(user_id))
        if current_company_id is not None and int(keeper["company_id"]) != current_company_id:
            bind.execute(
                sa.text("UPDATE settlements SET company_id = :company_id WHERE settlement_id = :settlement_id"),
                {"company_id": current_company_id, "settlement_id": int(keeper["settlement_id"])},
            )

    if delete_ids:
        bind.execute(
            sa.text("DELETE FROM settlements WHERE settlement_id IN :ids").bindparams(
                sa.bindparam("ids", expanding=True)
            ),
            {"ids": delete_ids},
        )

    if "statements" in inspector.get_table_names():
        statements = bind.execute(sa.text("""
            SELECT statement_id, user_id, year, month
            FROM statements
        """)).mappings().all()
        for statement in statements:
            if int(statement["user_id"]) not in affected_user_ids:
                continue
            totals = bind.execute(sa.text("""
                SELECT COALESCE(SUM(total_commission), 0) AS total_commission
                FROM settlements
                WHERE user_id = :user_id
                  AND settlement_type = 'monthly'
                  AND YEAR(settlement_date) = :year
                  AND MONTH(settlement_date) = :month
            """), {
                "user_id": int(statement["user_id"]),
                "year": int(statement["year"]),
                "month": int(statement["month"]),
            }).mappings().first()
            total_commission = int((totals or {}).get("total_commission") or 0)
            deducted_tax, deducted_local_tax, net_amount = _taxes(total_commission)
            company_id = users.get(int(statement["user_id"]))
            bind.execute(sa.text("""
                UPDATE statements
                SET total_commission = :total_commission,
                    deducted_tax = :deducted_tax,
                    deducted_local_tax = :deducted_local_tax,
                    net_amount = :net_amount,
                    company_id = COALESCE(:company_id, company_id)
                WHERE statement_id = :statement_id
            """), {
                "total_commission": total_commission,
                "deducted_tax": deducted_tax,
                "deducted_local_tax": deducted_local_tax,
                "net_amount": net_amount,
                "company_id": company_id,
                "statement_id": int(statement["statement_id"]),
            })

    inspector = sa.inspect(bind)
    existing = _constraint_names(inspector, "settlements")
    if OLD_UNIQUE in existing:
        op.drop_constraint(OLD_UNIQUE, "settlements", type_="unique")
    inspector = sa.inspect(bind)
    existing = _constraint_names(inspector, "settlements")
    if NEW_UNIQUE not in existing:
        op.create_unique_constraint(
            NEW_UNIQUE,
            "settlements",
            ["user_id", "settlement_type", "settlement_date"],
        )


def downgrade() -> None:
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    if "settlements" not in inspector.get_table_names():
        return
    existing = _constraint_names(inspector, "settlements")
    if NEW_UNIQUE in existing:
        op.drop_constraint(NEW_UNIQUE, "settlements", type_="unique")
    inspector = sa.inspect(bind)
    existing = _constraint_names(inspector, "settlements")
    if OLD_UNIQUE not in existing:
        op.create_unique_constraint(
            OLD_UNIQUE,
            "settlements",
            ["user_id", "company_id", "settlement_type", "settlement_date"],
        )
