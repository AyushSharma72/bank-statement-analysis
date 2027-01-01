import re

from app.models.statement import Transaction

# Business suffixes that indicate a merchant rather than a personal name.
BUSINESS_SUFFIXES: frozenset[str] = frozenset(
    {
        "STORE",
        "STORES",
        "MART",
        "PHARMACY",
        "MEDICAL",
        "CLINIC",
        "HOSPITAL",
        "TRADERS",
        "TRADING",
        "CAFE",
        "COFFEE",
        "RESTAURANT",
        "HOTEL",
        "BAKERY",
        "ENTERPRISES",
        "ENTERPRISE",
        "INDUSTRIES",
        "PVT",
        "LTD",
        "LIMITED",
        "LLP",
        "CORP",
        "CORPORATION",
        "CO",
        "SOLUTIONS",
        "SERVICES",
        "TECH",
        "TECHNOLOGIES",
        "MOTORS",
        "TRAVELS",
        "ELECTRONICS",
        "JEWELLERS",
        "SUPERMARKET",
        "MALL",
        "BOOKS",
        "COMMUNICATIONS",
        "PAYMENTS",
        "BANK",
        "FINANCE",
        "BROKING",
        "INSURANCE",
    }
)

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}\b")
_UPI_ID_RE = re.compile(r"\b[A-Za-z0-9._-]+@[A-Za-z0-9.-]+\b")
_PAN_RE = re.compile(r"\b[A-Z]{5}\d{4}[A-Z]\b")
_IFSC_RE = re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b")
_SBI_BRANCH_RE = re.compile(
    r"\bAT\s+\d{4,6}(?:\s+[A-Z][A-Z0-9,.-]*){1,4}",
    re.IGNORECASE,
)
_CARD_RE = re.compile(r"\b(?:\d{4}[X*]{4,12}\d{4}|[X*]{4,12}\d{4})\b", re.IGNORECASE)
_ALNUM_UTR_RE = re.compile(r"\b(?:[A-Z]{4}R\d{10,}|UTR\d{6,})\b")
_PHONE_RE = re.compile(r"(?<!\d)(?:\+91[\s-]?|0)?[6-9]\d{9}(?!\d)")
_UPI_REF_RE = re.compile(r"\b(UPI/(?:DR|CR))/(\d+)/", re.IGNORECASE)
_ACCOUNT_NUM_RE = re.compile(r"\b\d{9,18}\b")

_TITLED_NAME_RE = re.compile(
    r"\b(?:MR|MRS|MS|MISS|DR|SHRI|SMT|KUM)\.?\s+[A-Z][A-Za-z]+(?:\s+[A-Z][A-Za-z]+){0,3}\b",
    re.IGNORECASE,
)
_OF_NAME_RE = re.compile(
    r"\b(OF)\s+([A-Z][A-Za-z]+(?:\s+[A-Z][A-Za-z]+){1,3})\b"
)
_RAIL_NAME_RE = re.compile(
    r"\b((?:UPI/(?:DR|CR)|IMPS/P2A)/\[REF\]/)([^/\n]+)(/)"
)
_NEFT_NAME_RE = re.compile(
    r"\b(NEFT\*\[IFSC\]\*\[REF\]\*)([^*|\n]+)"
)
_WHITESPACE_RE = re.compile(r"\s+")


def has_business_suffix(name: str) -> bool:
    """Return True if any token in `name` is a known business/merchant suffix."""
    tokens = re.findall(r"[A-Za-z]+", name.upper())
    return any(tok in BUSINESS_SUFFIXES for tok in tokens)


def _is_personal_name_candidate(candidate: str) -> bool:
    """
    Heuristic for P2P personal names in structured rail slots:
    must have 2+ alphabetic words, no digits, and no business suffix.
    """
    cleaned = candidate.strip()
    if not cleaned or any(ch.isdigit() for ch in cleaned):
        return False
    if has_business_suffix(cleaned):
        return False
    words = [w for w in re.split(r"\s+", cleaned) if w]
    return len(words) >= 2 and all(re.fullmatch(r"[A-Za-z.]+", w) for w in words)


def mask_text(text: str) -> str:
    """
    Strip PII from bank statement text using a layered, order-sensitive pipeline
    while preserving merchant names that carry business suffixes.
    """
    if not text:
        return ""

    masked = _WHITESPACE_RE.sub(" ", text).strip()

    # 1. Structured identifiers first
    masked = _EMAIL_RE.sub("[EMAIL]", masked)
    masked = _UPI_ID_RE.sub("[UPI_ID]", masked)
    masked = _PAN_RE.sub("[PAN]", masked)
    masked = _IFSC_RE.sub("[IFSC]", masked)
    masked = _SBI_BRANCH_RE.sub("[BRANCH]", masked)
    masked = _CARD_RE.sub("[CARD]", masked)
    masked = _ALNUM_UTR_RE.sub("[REF]", masked)

    # 2. Numeric identifiers (phones, UPI refs, account numbers).
    masked = _PHONE_RE.sub("[PHONE]", masked)
    masked = _UPI_REF_RE.sub(r"\1/[REF]/", masked)
    masked = _ACCOUNT_NUM_RE.sub("[ACCOUNT]", masked)

    # 3. Context-aware personal names (respecting business-suffix guard).
    def _replace_titled(match: re.Match[str]) -> str:
        val = match.group(0)
        return val if has_business_suffix(val) else "[PERSON]"

    masked = _TITLED_NAME_RE.sub(_replace_titled, masked)

    def _replace_of_name(match: re.Match[str]) -> str:
        prefix, name = match.group(1), match.group(2)
        if has_business_suffix(name):
            return match.group(0)
        return f"{prefix} [PERSON]"

    masked = _OF_NAME_RE.sub(_replace_of_name, masked)

    def _replace_rail_name(match: re.Match[str]) -> str:
        prefix, name, suffix = match.group(1), match.group(2), match.group(3)
        if _is_personal_name_candidate(name):
            return f"{prefix}[PERSON]{suffix}"
        return match.group(0)

    masked = _RAIL_NAME_RE.sub(_replace_rail_name, masked)

    def _replace_neft_name(match: re.Match[str]) -> str:
        prefix, name = match.group(1), match.group(2)
        if _is_personal_name_candidate(name):
            return f"{prefix}[PERSON]"
        return match.group(0)

    masked = _NEFT_NAME_RE.sub(_replace_neft_name, masked)

    return masked


def mask_transaction(tx: Transaction) -> Transaction:
    """Return a copy of `tx` with `masked_narration` populated."""
    return tx.model_copy(update={"masked_narration": mask_text(tx.narration)})
