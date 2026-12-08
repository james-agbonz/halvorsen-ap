import csv
import os
import re
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path

from .checks import KnownInvoice, PurchaseOrder, Vendor
from .config import get_config, path_from_root
from .normalize import ein_key, invoice_key, money


@dataclass
class ReferenceData:
    vendors: list[Vendor]
    pos: dict[str, PurchaseOrder]
    invoices: list[KnownInvoice]
    source: str              # live | snapshot
    note: str = ""


@dataclass
class PostResult:
    outcome: str             # posted | refused | already_there | unknown
    erp_id: str | None = None
    reasons: list[str] | None = None
    url: str | None = None


def _amount(text: str) -> Decimal:
    return money(re.sub(r"[^\d.\-]", "", text))


# ---------------------------------------------------------------------------------- snapshot
def load_snapshot(folder: Path | None = None) -> ReferenceData:
    folder = folder or path_from_root(get_config()["erp"]["snapshot_dir"])
    vendors = [Vendor(r["vendor_id"], r["name"], ein_key(r["tax_id"]))
               for r in csv.DictReader(open(folder / "vendors.csv"))]
    pos = {r["po_number"].upper(): PurchaseOrder(r["po_number"], r["vendor_id"], money(r["approved_amount"]))
           for r in csv.DictReader(open(folder / "purchase_orders.csv"))}
    invoices = [KnownInvoice(r["vendor_id"], r["invoice_number"], "history")
                for r in csv.DictReader(open(folder / "invoice_history.csv"))]
    return ReferenceData(vendors, pos, invoices, "snapshot", "CSV files from the assignment")


# ---------------------------------------------------------------------------------- live ERP
class ERPClient:
    def __init__(self, headless: bool | None = None):
        cfg = get_config()["erp"]
        self.base = os.getenv("ERP_BASE_URL", cfg["base_url"]).rstrip("/")
        self.timeout = cfg["timeout_ms"]
        self.headless = cfg["headless"] if headless is None else headless
        self._pw = self._browser = self.page = None

    # -- session ---------------------------------------------------------------
    def __enter__(self):
        from playwright.sync_api import sync_playwright
        self._pw = sync_playwright().start()
        self._browser = self._pw.chromium.launch(headless=self.headless)
        self.page = self._browser.new_page()
        self.page.set_default_timeout(self.timeout)
        self._login()
        return self

    def __exit__(self, *exc):
        if self._browser:
            self._browser.close()
        if self._pw:
            self._pw.stop()

    def _goto(self, path: str):
        self.page.goto(self.base + path, wait_until="domcontentloaded")
        if self._on_login_page():
            self._login()
            self.page.goto(self.base + path, wait_until="domcontentloaded")

    def _on_login_page(self) -> bool:
        return self.page.locator("input[type=password]").count() > 0

    def _login(self):
        self.page.goto(self.base + "/", wait_until="domcontentloaded")
        if not self._on_login_page():
            return
        email, password = os.getenv("ERP_EMAIL"), os.getenv("ERP_PASSWORD")
        if not email or not password:
            raise RuntimeError("The ERP asks for a login: set ERP_EMAIL and ERP_PASSWORD in .env")
        page = self.page
        page.locator(os.getenv("ERP_EMAIL_SELECTOR", "#email, input[name=email], input[type=email]")).first.fill(email)
        page.locator("input[type=password]").first.fill(password)
        page.locator(os.getenv("ERP_LOGIN_BUTTON", "button[type=submit], input[type=submit]")).first.click()
        page.wait_for_load_state("domcontentloaded")
        if self._on_login_page():
            raise RuntimeError("ERP login failed: check ERP_EMAIL / ERP_PASSWORD")

    def _table_rows(self) -> list[list[str]]:
        self.page.locator("table").first.wait_for()
        rows = self.page.locator("table tbody tr")
        return [[c.strip() for c in rows.nth(i).locator("td").all_inner_texts()] for i in range(rows.count())]

    # -- reads -----------------------------------------------------------------
    def read_vendors(self) -> list[Vendor]:
        self._goto("/vendors")
        out = []
        for cells in self._table_rows():
            vid = next((c for c in cells if re.fullmatch(r"V\d{3,}", c)), None)
            ein = next((ein_key(c) for c in cells if "EIN" in c or re.search(r"\d{2}-\d{7}", c)), None)
            name = next((c for c in cells if c and c != vid and not re.search(r"\d{2}-\d{7}", c)), "")
            if vid and ein:
                out.append(Vendor(vid, name, ein))
        if not out:
            raise RuntimeError("Vendors page had no rows I could read")
        return out

    def read_pos(self, vendors: list[Vendor]) -> dict[str, PurchaseOrder]:
        by_name = {v.name.lower(): v.vendor_id for v in vendors}
        self._goto("/purchase-orders")
        out = {}
        for cells in self._table_rows():
            po = next((c for c in cells if re.fullmatch(r"PO-[\w-]+", c, re.I)), None)
            amount = next((c for c in reversed(cells) if re.fullmatch(r"[\d,]+\.\d{2}", c)), None)
            vid = next((by_name[c.lower()] for c in cells if c.lower() in by_name), None)
            vid = vid or next((c for c in cells if re.fullmatch(r"V\d{3,}", c)), None)
            if po and amount and vid:
                out[po.upper()] = PurchaseOrder(po, vid, _amount(amount))
        if not out:
            raise RuntimeError("Purchase Orders page had no rows I could read")
        return out

    def _parse_invoice_table(self, vendors: list[Vendor]) -> list[KnownInvoice]:
        """Columns are found by header name ("Invoice", "Vendor"), so a new column doesn't break us."""
        by_name = {v.name.lower(): v.vendor_id for v in vendors}
        table = self.page.locator("table").first
        if not table.count():
            return []
        headers = [h.strip().lower() for h in table.locator("thead th").all_inner_texts()]
        col_no = next((i for i, h in enumerate(headers) if "invoice" in h), None)
        col_vendor = next((i for i, h in enumerate(headers) if "vendor" in h), None)
        out = []
        rows = table.locator("tbody tr")
        for i in range(rows.count()):
            row = rows.nth(i)
            cells = [c.strip() for c in row.locator("td").all_inner_texts()]
            if col_no is None or col_vendor is None or len(cells) <= max(col_no, col_vendor):
                continue
            vendor_cell = cells[col_vendor].lower()
            vid = by_name.get(vendor_cell) or next((v for n, v in by_name.items() if n in vendor_cell), None)
            vid = vid or (re.search(r"V\d{3,}", cells[col_vendor]) or [None])[0]
            link = row.locator("a[href*='/invoices/']").first
            href = link.get_attribute("href") if link.count() else ""
            erp_id = (re.search(r"/invoices/(\w+)", href or "") or [None, ""])[1]
            if vid and cells[col_no]:
                out.append(KnownInvoice(vid, cells[col_no], "erp", erp_id))
        return out

    def read_invoices(self, vendors: list[Vendor]) -> list[KnownInvoice]:
        self._goto("/invoices")
        return self._parse_invoice_table(vendors)

    def read_reference(self) -> ReferenceData:
        vendors = self.read_vendors()
        return ReferenceData(vendors, self.read_pos(vendors), self.read_invoices(vendors), "live",
                             f"Read from {self.base}")

    def find_invoice(self, vendor_id: str, number: str, vendors: list[Vendor] | None = None) -> KnownInvoice | None:
        """Search the Invoices page; match on vendor + normalised number (so 'RS 88104' finds 'RS-88104')."""
        vendors = vendors or self.read_vendors()
        self._goto("/invoices")
        search = self.page.locator("#search, input[name=q], input[type=search]").first
        if search.count():
            # search on the trailing digits so spacing differences still match
            digits = re.sub(r"[^0-9]", "", number)
            search.fill(digits[-5:] if digits else number)
            button = self.page.locator("#search-button, button[type=submit]").first
            if button.count():
                button.click()
            else:
                search.press("Enter")
            self.page.wait_for_load_state("domcontentloaded")
        key = invoice_key(number)
        return next((k for k in self._parse_invoice_table(vendors)
                     if k.vendor_id == vendor_id and invoice_key(k.invoice_number) == key), None)

    def reference_of(self, erp_id: str) -> str | None:
        """The 'Source reference' shown on an ERP invoice page."""
        if not erp_id:
            return None
        self._goto(f"/invoices/{erp_id}")
        text = self.page.locator("main").inner_text()
        m = re.search(r"source reference\s*\n\s*(.+)", text, re.I)
        value = m.group(1).strip() if m else ""
        return None if value in ("", "-") else value

    # -- write -----------------------------------------------------------------
    def post_invoice(self, *, vendor_id: str, invoice_number: str, invoice_date: str, po_number: str | None,
                     subtotal: Decimal, tax: Decimal, total: Decimal, description: str, reference: str) -> PostResult:
        existing = self.find_invoice(vendor_id, invoice_number)
        if existing:
            return PostResult("already_there", erp_id=existing.ref,
                              reasons=[f"{existing.invoice_number} is already in the ERP for {vendor_id}"])

        self._goto("/invoices/new")
        page = self.page
        page.locator("#vendor_id").select_option(value=vendor_id)
        page.locator("#invoice_number").fill(invoice_number)
        page.locator("#invoice_date").fill(invoice_date)
        page.locator("#po_number").fill(po_number or "")
        page.locator("#subtotal").fill(f"{subtotal:.2f}")
        page.locator("#tax").fill(f"{tax:.2f}")
        page.locator("#total").fill(f"{total:.2f}")
        page.locator("#description").fill(description[:1000])
        page.locator("#reference").fill(reference)
        page.locator("#post-invoice").click()

        try:
            page.wait_for_function(
                "() => document.querySelector('#flash-error') || !location.pathname.endsWith('/invoices/new')",
                timeout=self.timeout)
        except Exception:
            return PostResult("unknown", url=page.url, reasons=["No answer from the ERP after submit"])

        if page.locator("#flash-error").count():
            reasons = page.locator("#flash-error li").all_inner_texts() or [page.locator("#flash-error").inner_text()]
            return PostResult("refused", reasons=[r.strip() for r in reasons], url=page.url)
        m = re.search(r"/invoices/(\w+)", page.url)
        if m and m.group(1) != "new":
            return PostResult("posted", erp_id=m.group(1), url=page.url)
        # Moved somewhere else (e.g. the list). Confirm by searching rather than guessing.
        found = self.find_invoice(vendor_id, invoice_number)
        if found:
            return PostResult("posted", erp_id=found.ref, url=page.url)
        return PostResult("unknown", url=page.url, reasons=["Submitted, but the invoice can't be found in the ERP"])


def load_reference(live: bool = True) -> ReferenceData:
    """Live ERP first. Falls back to the CSV snapshot only if config allows, and says so."""
    if live:
        try:
            with ERPClient() as erp:
                return erp.read_reference()
        except Exception as exc:  # noqa: BLE001
            if not get_config()["erp"]["fallback_to_snapshot"]:
                raise
            snap = load_snapshot()
            snap.note = f"ERP read failed ({exc.__class__.__name__}: {exc}); used the CSV snapshot"
            return snap
    return load_snapshot()


class FakeERP:

    def __init__(self, reference: ReferenceData | None = None):
        self.reference = reference or load_snapshot()
        self.posted: list[dict] = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return None

    def read_reference(self) -> ReferenceData:
        posted = [KnownInvoice(p["vendor_id"], p["invoice_number"], "erp", p["erp_id"]) for p in self.posted]
        r = self.reference
        return ReferenceData(r.vendors, r.pos, r.invoices + posted, r.source, r.note)

    def reference_of(self, erp_id: str) -> str | None:
        return next((p["reference"] for p in self.posted if p["erp_id"] == erp_id), None)

    def find_invoice(self, vendor_id: str, number: str, vendors=None) -> KnownInvoice | None:
        key = invoice_key(number)
        pool = self.reference.invoices + [KnownInvoice(p["vendor_id"], p["invoice_number"], "erp", p["erp_id"])
                                          for p in self.posted]
        return next((k for k in pool if k.vendor_id == vendor_id and invoice_key(k.invoice_number) == key), None)

    def post_invoice(self, **fields) -> PostResult:
        if self.find_invoice(fields["vendor_id"], fields["invoice_number"]):
            return PostResult("refused", reasons=[f"Duplicate: invoice {fields['invoice_number']} already exists for this vendor"])
        erp_id = str(100 + len(self.posted) + 1)
        self.posted.append({**fields, "erp_id": erp_id})
        return PostResult("posted", erp_id=erp_id, url=f"/invoices/{erp_id}")
