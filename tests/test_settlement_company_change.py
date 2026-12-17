"""소속 변경 후 재정산이 같은 달 정산을 갱신하는지 검증한다."""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.database import Base
from app.models import Company, Settlement, Statement, User
from app.services.settlement_service import SettlementService


def _session(*, allow_duplicate_settlements: bool = False):
    engine = create_engine("sqlite:///:memory:")
    Base.metadata.create_all(
        engine,
        tables=[Company.__table__, User.__table__, Settlement.__table__, Statement.__table__],
    )
    db = sessionmaker(bind=engine)()
    if allow_duplicate_settlements:
        # 운영 DB에는 아직 예전 unique(user, company, type, date)가 있어
        # 같은 달 정산이 소속만 다르게 2건 들어갈 수 있다.
        db.execute(text("DROP TABLE settlements"))
        db.execute(text("""
            CREATE TABLE settlements (
                settlement_id INTEGER NOT NULL,
                user_id INTEGER NOT NULL,
                company_id INTEGER NOT NULL,
                statement_id INTEGER,
                settlement_type VARCHAR(20) NOT NULL,
                settlement_date DATETIME NOT NULL,
                total_commission INTEGER,
                deducted_tax INTEGER,
                deducted_local_tax INTEGER,
                net_settlement_amount INTEGER,
                commission_details TEXT,
                is_paid BOOLEAN,
                paid_date DATETIME,
                statement_number VARCHAR(50),
                statement_status VARCHAR(20),
                statement_issued_at DATETIME,
                statement_confirmed_at DATETIME,
                created_at DATETIME DEFAULT (CURRENT_TIMESTAMP),
                updated_at DATETIME DEFAULT (CURRENT_TIMESTAMP),
                PRIMARY KEY (settlement_id)
            )
        """))
        db.commit()
    return db


def _seed_user(db, company_id: int = 2) -> None:
    db.add(Company(company_id=1, name="이전 지사", company_type="BRANCH", code="OLD01"))
    db.add(Company(company_id=2, name="현재 지사", company_type="BRANCH", code="NEW01"))
    db.add(User(
        user_id=1465,
        name="최정윤",
        email="teacher@example.com",
        company_id=company_id,
        role_id=3,
        password_hash="x",
    ))
    db.commit()


def test_find_existing_settlement_updates_row_after_company_change():
    db = _session()
    _seed_user(db, company_id=2)
    settlement_date = datetime(2026, 11, 1)
    db.add(Settlement(
        settlement_id=18895,
        user_id=1465,
        company_id=1,
        settlement_type="monthly",
        settlement_date=settlement_date,
        total_commission=204000,
        commission_details="[]",
    ))
    db.commit()

    existing = SettlementService.find_existing_settlement(
        db,
        user_id=1465,
        settlement_type="monthly",
        settlement_date=settlement_date,
        company_id=2,
    )

    assert existing is not None
    assert existing.settlement_id == 18895
    assert existing.company_id == 2
    assert db.query(Settlement).count() == 1


def test_collapse_keeps_current_company_row_and_refreshes_statement():
    db = _session(allow_duplicate_settlements=True)
    _seed_user(db, company_id=2)
    settlement_date = datetime(2026, 11, 1)
    db.add(Settlement(
        settlement_id=18895,
        user_id=1465,
        company_id=1,
        settlement_type="monthly",
        settlement_date=settlement_date,
        total_commission=204000,
        deducted_tax=6120,
        deducted_local_tax=610,
        net_settlement_amount=197270,
        commission_details="[]",
        statement_number="ST-202611-OLD-001",
    ))
    db.add(Settlement(
        settlement_id=19181,
        user_id=1465,
        company_id=2,
        settlement_type="monthly",
        settlement_date=settlement_date,
        total_commission=204000,
        deducted_tax=6120,
        deducted_local_tax=610,
        net_settlement_amount=197270,
        commission_details="[]",
        statement_number="ST-202611-NEW-001",
    ))
    db.add(Statement(
        statement_id=1,
        statement_number="ST-202611-OLD-001",
        user_id=1465,
        company_id=1,
        year=2026,
        month=11,
        total_commission=408000,
        deducted_tax=12240,
        deducted_local_tax=1220,
        net_amount=394540,
    ))
    db.commit()

    deleted = SettlementService.collapse_duplicate_settlements(db)
    db.commit()

    rows = db.query(Settlement).all()
    statement = db.query(Statement).one()
    assert deleted == 1
    assert len(rows) == 1
    assert rows[0].settlement_id == 19181
    assert rows[0].company_id == 2
    assert statement.total_commission == 204000
    assert statement.company_id == 2
    assert statement.net_amount == 197270
