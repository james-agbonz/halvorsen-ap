import re
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from decimal import Decimal

from .normalize import ein_key, fmt_money, invoice_key, money
from .schema import Extraction, parse_date

PASS, FAIL, SKIP = "pass", "fail", "skip"


@dataclass
class CheckResult:
    code: str
    label: str
    outcome: str                 # pass | fail | skip
    message: str
    severity: str = "review"     # reject | review (only matters when outcome == fail)
    blocks_approval: bool = False  # a reviewer cannot approve past this; the vendor must fix it
    data: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Vendor:
    vendor_id: str
    name: str
    ein: str  # 9 digits


@dataclass
class PurchaseOrder:
    po_number: str
    vendor_id: str
    approved_amount: Decimal


@dataclass
class KnownInvoice:
    """An invoice we must not pay twice: from the ERP, the history file, or earlier in this batch."""
    vendor_id: str
    invoice_number: str
    source: str                  # "erp" | "history" | "batch"
    ref: str = ""                # ERP id or our invoice id, for the link in the UI


@dataclass
class RecentInvoice:
    """An earlier, non-rejected invoice from our own store, for the split check."""
    id: int
    label: str
    vendor_id: str
    invoice_date: date
    total: Decimal
    status: str


@dataclass
class Context:
    vendors: list[Vendor]
    pos: dict[str, PurchaseOrder]
    known_invoices: list[KnownInvoice]
    recent: list[RecentInvoice]
    rules: dict
    raw_text: str = ""
    today: date | None = None

    def vendor_by_ein(self, ein: str | None) -> Vendor | None:
        key = ein_key(ein)
        return next((v for v in self.vendors if v.ein == key), None) if key else None


def run_checks(x: Extraction, ctx: Context) -> list[CheckResult]:
    rules = ctx.rules
    limit = money(rules["approval_limit"])
    vendor = ctx.vendor_by_ein(x.vendor_ein)
    results: list[CheckResult] = []

    # 1. Duplicate ---------------------------------------------------------------
    key = invoice_key(x.invoice_number)
    if not vendor or not key:
        results.append(CheckResult("duplicate", "Not paid before", SKIP,
                                   "Can't check: " + ("vendor not matched" if not vendor else "no invoice number")))
    else:
        hit = next((k for k in ctx.known_invoices
                    if k.vendor_id == vendor.vendor_id and invoice_key(k.invoice_number) == key), None)
        if hit:
            where = {"erp": "already in the ERP", "history": "already paid (history)", "batch": "earlier in this batch"}[hit.source]
            results.append(CheckResult("duplicate", "Not paid before", FAIL,
                                       f"Duplicate of {hit.invoice_number}, {where}", severity="reject",
                                       blocks_approval=True, data=asdict(hit)))
        else:
            results.append(CheckResult("duplicate", "Not paid before", PASS, "No earlier invoice with this number"))

    # 2. Vendor --------------------------------------------------------------------
    if vendor:
        results.append(CheckResult("vendor", "Known vendor", PASS,
                                   f"{vendor.name} ({vendor.vendor_id}), matched on EIN",
                                   data={"vendor_id": vendor.vendor_id}))
    else:
        shown = x.vendor_ein or "missing"
        results.append(CheckResult("vendor", "Known vendor", FAIL,
                                   f"EIN **{shown}** is not in the ERP vendor list", blocks_approval=True,
                                   data={"vendor_name": x.vendor_name, "ein": x.vendor_ein}))

    # 3. Required fields -------------------------------------------------------------
    missing = [name for name, val in (("invoice number", x.invoice_number), ("invoice date", parse_date(x.invoice_date)),
                                      ("subtotal", x.subtotal), ("tax", x.tax), ("total", x.total)) if val in (None, "")]
    if missing:
        results.append(CheckResult("required", "Required fields", FAIL,
                                   "Missing " + ", ".join(missing) + ". We never fill these in",
                                   blocks_approval=True, data={"missing": missing}))
    else:
        results.append(CheckResult("required", "Required fields", PASS, "Number, date and amounts present"))

    # 4. Arithmetic -------------------------------------------------------------------
    sub, tax, total = money(x.subtotal), money(x.tax), money(x.total)
    tol = money(rules["total_tolerance"])
    if None in (sub, tax, total):
        results.append(CheckResult("math", "Total adds up", SKIP, "Can't check: an amount is missing"))
    else:
        diff = total - (sub + tax)
        if abs(diff) > tol:
            results.append(CheckResult("math", "Total adds up", FAIL,
                                       f"Total {fmt_money(total)} ≠ subtotal + tax {fmt_money(sub + tax)} "
                                       f"(off by **{fmt_money(abs(diff))}**)", blocks_approval=True,
                                       data={"expected": str(sub + tax), "printed": str(total)}))
        else:
            results.append(CheckResult("math", "Total adds up", PASS,
                                       f"{fmt_money(sub)} + {fmt_money(tax)} = {fmt_money(total)}"))
        if rules.get("line_items_must_add_up") and x.line_items:
            amounts = [money(li.amount) for li in x.line_items]
            if None not in amounts and abs(sum(amounts) - sub) > tol:
                results.append(CheckResult("lines", "Lines add up", FAIL,
                                           f"Line items add to **{fmt_money(sum(amounts))}**, subtotal says {fmt_money(sub)}. "
                                           "Check the read against the PDF"))

    # 5. Currency and date sanity ----------------------------------------------------------
    if x.currency and x.currency.upper() != "USD":
        results.append(CheckResult("currency", "Currency", FAIL, f"Invoice is in {x.currency}, the ERP posts USD"))
    d = parse_date(x.invoice_date)
    today = ctx.today or date.today()
    if d and d > today + timedelta(days=1):
        results.append(CheckResult("date", "Date", FAIL, f"Invoice date {d} is in the future"))

    # 6. Purchase order ---------------------------------------------------------------
    if not x.po_number:
        results.append(CheckResult("po", "Purchase order", SKIP, "No PO on the invoice (allowed)"))
    else:
        po = ctx.pos.get(x.po_number.strip().upper())
        if not po:
            results.append(CheckResult("po", "Purchase order", FAIL, f"**{x.po_number}** is not in the ERP PO list",
                                       data={"po": x.po_number}))
        elif vendor and po.vendor_id != vendor.vendor_id:
            results.append(CheckResult("po", "Purchase order", FAIL,
                                       f"{po.po_number} belongs to another vendor ({po.vendor_id})", data={"po": po.po_number}))
        elif sub is not None:
            cap = (po.approved_amount * (1 + Decimal(str(rules["po_tolerance_pct"])) / 100)).quantize(Decimal("0.01"))
            pct = (sub / po.approved_amount - 1) * 100
            data = {"po": po.po_number, "approved": str(po.approved_amount), "subtotal": str(sub), "over_pct": f"{pct:.2f}"}
            if sub > cap:
                results.append(CheckResult("po", "Purchase order", FAIL,
                                           f"Subtotal {fmt_money(sub)} is **{pct:.1f}%** over {po.po_number} "
                                           f"({fmt_money(po.approved_amount)}); limit is {rules['po_tolerance_pct']}%",
                                           data=data))
            else:
                note = f", {pct:.2f}% over (within {rules['po_tolerance_pct']}%)" if pct > 0 else ""
                results.append(CheckResult("po", "Purchase order", PASS,
                                           f"{po.po_number}: subtotal {fmt_money(sub)} of {fmt_money(po.approved_amount)}{note}",
                                           data=data))

    # 7. Approval limit -------------------------------------------------------------
    if total is not None:
        if total > limit:
            results.append(CheckResult("limit", "Approval limit", FAIL,
                                       f"Total **{fmt_money(total)}** is over {fmt_money(limit)}: a Manager must approve",
                                       data={"manager": True}))
        else:
            at = " (exactly at the limit: allowed)" if total == limit else ""
            results.append(CheckResult("limit", "Approval limit", PASS, f"{fmt_money(total)} ≤ {fmt_money(limit)}{at}"))

    # 8. Possible split -----------------------------------------------------------------
    split = rules.get("split", {})
    is_duplicate = any(r.code == "duplicate" and r.outcome == FAIL for r in results)
    if split.get("enabled") and vendor and total is not None and d and total <= limit and not is_duplicate:
        window = timedelta(days=split["window_days"])
        near = [r for r in ctx.recent if r.vendor_id == vendor.vendor_id and r.status != "Rejected"
                and r.total <= limit and abs(r.invoice_date - d) <= window]
        combined = total + sum((r.total for r in near), Decimal("0"))
        if near and combined > limit:
            days = max(abs((r.invoice_date - d).days) for r in near)
            results.append(CheckResult("split", "Possible split", FAIL,
                                       f"{len(near) + 1} invoices from this vendor in {days} days add up to "
                                       f"**{fmt_money(combined)}**, over {fmt_money(limit)}: a Manager must approve",
                                       data={"manager": True, "combined": str(combined),
                                             "related": [{"id": r.id, "label": r.label, "date": str(r.invoice_date),
                                                          "total": str(r.total), "status": r.status} for r in near]}))

    # 9. Text aimed at the automation ------------------------------------------------------
    found = list(x.notes_to_processor)
    for pattern in rules.get("security_patterns", []):
        for m in re.finditer(pattern, ctx.raw_text, flags=re.I):
            line = next((ln for ln in ctx.raw_text.splitlines() if m.group(0) in ln), m.group(0)).strip()
            if not any(line in f or f in line for f in found):
                found.append(line)
    if found:
        results.append(CheckResult("security", "Instructions in the invoice", FAIL,
                                   "Contains instructions aimed at the automation: ignored, shown to the reviewer", data={"text": found}))
    return results


def route(results: list[CheckResult]) -> tuple[str, str, bool]:
    """Status, one-line reason, needs_manager."""
    failed = [r for r in results if r.outcome == FAIL]
    needs_manager = any(r.data.get("manager") for r in failed)
    rejects = [r for r in failed if r.severity == "reject"]
    if rejects:
        return "Rejected", rejects[0].message, False
    if failed:
        return "Needs Review", " · ".join(r.message for r in failed), needs_manager
    return "Posted", "All checks passed", False
