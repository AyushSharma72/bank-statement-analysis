from datetime import date
from decimal import Decimal

from app.models.statement import Transaction
from app.services.categorizer import (
    categorize_bank_system_row,
    mask_and_categorize_transactions,
)
from app.services.pii_masking import mask_text, mask_transaction


def _tx(narration: str, debit: str = "100.00", credit: str = "0.00") -> Transaction:
    return Transaction(
        txn_date=date(2026, 10, 5),
        narration=narration,
        debit=Decimal(debit),
        credit=Decimal(credit),
        balance=Decimal("1000.00"),
    )


def test_adversarial_planted_identifiers_all_masked() -> None:
    planted = {
        "phone": "9876543210",
        "pan": "ABCDE1234F",
        "account": "0097696162090",
        "email": "rajesh.kumar@gmail.com",
        "name": "Rajesh Kumar",
        "branch_code": "30021",
        "branch_city": "SIYAGANJ,INDORE",
        "upi_handle": "rajesh99@okicici",
        "ifsc": "SBIN0001234",
        "utr": "SBINR12026100599881",
        "card": "4321XXXXXXXX9876",
    }

    raw = (
        f"DEP TFR NEFT*{planted['ifsc']}*{planted['utr']}*MR. {planted['name']} "
        f"PAN {planted['pan']} TEL +91-{planted['phone']} EMAIL {planted['email']} "
        f"UPI {planted['upi_handle']} CARD {planted['card']} "
        f"{planted['account']} AT {planted['branch_code']} {planted['branch_city']}"
    )

    masked = mask_text(raw)

    for label, token in planted.items():
        assert token not in masked, f"Planted {label} leaked in masked output: {masked}"

    assert "[IFSC]" in masked
    assert "[REF]" in masked
    assert "[PERSON]" in masked
    assert "[PAN]" in masked
    assert "[PHONE]" in masked
    assert "[EMAIL]" in masked
    assert "[UPI_ID]" in masked
    assert "[CARD]" in masked
    assert "[ACCOUNT]" in masked
    assert "[BRANCH]" in masked


def test_business_suffix_guard_preserves_merchants_and_masks_p2p() -> None:
    merchant_upi = (
        "WDL TFR UPI/DR/630507004656/SHARMA STORE/HDFC/"
        "sharmastore@okhdfcbank/Groceries 0097696162090 AT 30021 SIYAGANJ,INDORE"
    )
    masked_merchant = mask_text(merchant_upi)
    assert "SHARMA STORE" in masked_merchant
    assert "630507004656" not in masked_merchant
    assert "sharmastore@okhdfcbank" not in masked_merchant
    assert "0097696162090" not in masked_merchant
    assert "SIYAGANJ,INDORE" not in masked_merchant

    p2p_upi = (
        "DEP TFR UPI/CR/630507123456/PRIYA VERMA/SBIN/"
        "priya.verma@oksbi/Rent 0097696162090 AT 30021 SIYAGANJ,INDORE"
    )
    masked_p2p = mask_text(p2p_upi)
    assert "PRIYA VERMA" not in masked_p2p
    assert "[PERSON]" in masked_p2p
    assert "priya.verma@oksbi" not in masked_p2p


def test_single_word_merchant_preserved_in_upi() -> None:
    raw = "WDL TFR UPI/DR/630507004656/MYJIO/HDFC/myjio4.eas@okicici/Pay"
    masked = mask_text(raw)
    assert "MYJIO" in masked
    assert "[REF]" in masked
    assert "[UPI_ID]" in masked


def test_bank_system_category_rules() -> None:
    cases = [
        ("ATM WDL-ATM CASH 123456 INDORE", "ATM/Cash"),
        ("BY TRANSFER-FIRDFTFRREF OF MR. RAJESH KUMAR", "Transfers"),
        ("NEFT SALARY ACME CORP", "Salary/Income"),
        ("INT.PD: 01-07-2026 TO 30-09-2026", "Fees/Interest"),
        ("SMS CHRG FOR QTR", "Fees/Interest"),
        ("WDL TFR UPI/DR/630507004656/SWIGGY/HDFC/swiggy@okicici/Food", "Uncategorised"),
        ("WDL TFR UPI/DR/630507004656/SHARMA STORE/HDFC/store@okicici/Pay", "Uncategorised"),
    ]

    for narration, expected_cat in cases:
        tx = mask_transaction(_tx(narration))
        assert categorize_bank_system_row(tx) == expected_cat


def test_mask_and_categorize_transactions_pipeline() -> None:
    txs = [
        _tx("ATM WDL MUMBAI 0097696162090 AT 30021 SIYAGANJ,INDORE"),
        _tx("WDL TFR UPI/DR/630507004656/APOLLO PHARMACY/SBIN/apollo@oksbi/Meds"),
    ]
    processed = mask_and_categorize_transactions(txs)

    assert processed[0].category == "ATM/Cash"
    assert "0097696162090" not in (processed[0].masked_narration or "")

    assert processed[1].category == "Uncategorised"
    assert "APOLLO PHARMACY" in (processed[1].masked_narration or "")
    assert "apollo@oksbi" not in (processed[1].masked_narration or "")
