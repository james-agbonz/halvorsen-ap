import re
from decimal import ROUND_HALF_UP, Decimal


def invoice_key(number: str | None) -> str | None:
    """'RS-88104', 'rs 88104' and 'RS88104' are the same invoice: ignore case, spaces and dashes."""
    if not number:
        return None
    key = re.sub(r"[\s\-]", "", number).lower()
    return key or None


def ein_key(ein: str | None) -> str | None:
    """'EIN 25-1340011', '25-1340011' and '251340011' are the same EIN: keep the 9 digits."""
    if not ein:
        return None
    digits = re.sub(r"\D", "", ein)
    return digits if len(digits) == 9 else None


def money(value) -> Decimal | None:
    """Exact cents. Floats from the model become Decimal before any comparison."""
    if value is None or value == "":
        return None
    if isinstance(value, str):
        value = value.replace(",", "").replace("$", "").strip()
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def plain(text: str | None) -> str:
    return (text or "").replace("**", "")


def fmt_money(value) -> str:
    d = money(value)
    return "—" if d is None else f"${d:,.2f}"
