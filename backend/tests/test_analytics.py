from datetime import date
from decimal import Decimal

from fastapi.testclient import TestClient

from app.core.config import settings
from app.main import create_app
from app.models.statement import StatementData, StatementMetadata, Transaction
from app.services.reconciliation import reconcile_statement
from app.services.session import SessionManager


def _seed_session_with_statement(manager: SessionManager) -> TestClient:
    client = TestClient(
        create_app(),
        base_url="https://testserver",
        raise_server_exceptions=False,
    )
    init_res = client.post("/api/session")
    assert init_res.status_code == 200
    session_id = client.cookies.get(settings.session_cookie_name)
    assert session_id is not None

    session = manager.get_session(session_id)
    assert session is not None

    txs = [
        Transaction(
            txn_date=date(2026, 10, 1),
            narration="NEFT SALARY ACME CORP",
            masked_narration="NEFT SALARY ACME CORP",
            debit=Decimal("0.00"),
            credit=Decimal("100000.00"),
            balance=Decimal("100000.00"),
            category="Salary/Income",
        ),
        Transaction(
            txn_date=date(2026, 10, 5),
            narration="UPI/DR/123456/SWIGGY",
            masked_narration="UPI/DR/[REF]/SWIGGY",
            debit=Decimal("450.50"),
            credit=Decimal("0.00"),
            balance=Decimal("99549.50"),
            category="Uncategorised",
        ),
        Transaction(
            txn_date=date(2026, 10, 10),
            narration="ATM WDL MUMBAI",
            masked_narration="ATM WDL MUMBAI",
            debit=Decimal("10000.00"),
            credit=Decimal("0.00"),
            balance=Decimal("89549.50"),
            category="ATM/Cash",
        ),
        Transaction(
            txn_date=date(2026, 11, 2),
            narration="UPI/DR/999888/SHARMA STORE",
            masked_narration="UPI/DR/[REF]/SHARMA STORE",
            debit=Decimal("1549.50"),
            credit=Decimal("0.00"),
            balance=Decimal("88000.00"),
            category="Groceries",
        ),
    ]
    statement = StatementData(
        metadata=StatementMetadata(bank="SBI", account_type="Savings"),
        opening_balance=Decimal("0.00"),
        closing_balance=Decimal("88000.00"),
        transactions=txs,
    )
    session.statement = statement
    session.reconciliation = reconcile_statement(
        txs,
        opening_balance=Decimal("0.00"),
        closing_balance=Decimal("88000.00"),
    )
    manager.save_session(session)
    return client


def test_summary_exact_decimal_totals_and_percentages(
    isolated_fake_redis_session_manager: SessionManager,
) -> None:
    client = _seed_session_with_statement(isolated_fake_redis_session_manager)
    res = client.get("/api/summary")
    assert res.status_code == 200
    data = res.json()

    # Total income = 100000.00, Total spend = 450.50 + 10000.00 + 1549.50 = 12000.00
    assert data["bank"] == "SBI"
    assert data["total_income"] == "100000.00"
    assert data["total_spend"] == "12000.00"
    assert data["net_savings"] == "88000.00"
    assert data["transaction_count"] == 4
    assert data["reconciliation"]["status"] == "matched"

    assert len(data["months"]) == 2
    oct_m, nov_m = data["months"]
    assert oct_m["month"] == "2026-10"
    assert oct_m["income"] == "100000.00"
    assert oct_m["spend"] == "10450.50"
    assert oct_m["net_savings"] == "89549.50"
    assert nov_m["month"] == "2026-11"
    assert nov_m["income"] == "0.00"
    assert nov_m["spend"] == "1549.50"
    assert nov_m["net_savings"] == "-1549.50"

    cats = {c["category"]: c for c in data["categories"]}
    # 10000 / 12000 * 100 = 83.33%
    assert cats["ATM/Cash"]["spend_percentage"] == "83.33"
    # 1549.50 / 12000 * 100 = 12.9125 -> 12.91%
    assert cats["Groceries"]["spend_percentage"] == "12.91"
    # 450.50 / 12000 * 100 = 3.7541... -> 3.75%
    assert cats["Uncategorised"]["spend_percentage"] == "3.75"


def test_transactions_filtering_and_manual_category_override(
    isolated_fake_redis_session_manager: SessionManager,
) -> None:
    client = _seed_session_with_statement(isolated_fake_redis_session_manager)
    csrf_token = client.cookies.get(settings.csrf_cookie_name)
    assert csrf_token is not None

    # Filter by month
    res_nov = client.get("/api/transactions", params={"month": "2026-11"})
    assert res_nov.status_code == 200
    assert res_nov.json()["filtered_count"] == 1
    assert res_nov.json()["transactions"][0]["narration"] == "UPI/DR/999888/SHARMA STORE"

    # Filter by type=credit
    res_credit = client.get("/api/transactions", params={"type": "credit"})
    assert res_credit.status_code == 200
    assert res_credit.json()["filtered_count"] == 1
    assert res_credit.json()["transactions"][0]["credit"] == "100000.00"

    # Filter by search
    res_search = client.get("/api/transactions", params={"search": "swiggy"})
    assert res_search.status_code == 200
    assert res_search.json()["filtered_count"] == 1
    swiggy_id = res_search.json()["transactions"][0]["id"]

    # PATCH without CSRF -> 403
    patch_no_csrf = client.patch(
        f"/api/transactions/{swiggy_id}",
        json={"category": "Food & Dining"},
    )
    assert patch_no_csrf.status_code == 403

    # PATCH with valid CSRF -> 200 and updates summary
    patch_ok = client.patch(
        f"/api/transactions/{swiggy_id}",
        json={"category": "Food & Dining"},
        headers={"X-CSRF-Token": csrf_token},
    )
    assert patch_ok.status_code == 200
    assert patch_ok.json()["category"] == "Food & Dining"

    summary_after = client.get("/api/summary").json()
    cats_after = {c["category"]: c for c in summary_after["categories"]}
    assert "Food & Dining" in cats_after
    assert cats_after["Food & Dining"]["total_spend"] == "450.50"
    assert "Uncategorised" not in cats_after
