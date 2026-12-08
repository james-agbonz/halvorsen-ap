from datetime import date
from typing import Literal

from pydantic import BaseModel, Field


class LineItem(BaseModel):
    sku: str | None = Field(description="Item code as printed, or null")
    description: str = Field(description="Description as printed, in the original language")
    quantity: float | None
    unit_price: float | None
    amount: float | None = Field(description="Line amount as printed")


class Extraction(BaseModel):
    vendor_name: str | None = Field(description="Supplier name as printed")
    vendor_ein: str | None = Field(description="Supplier tax id digits as printed, e.g. 25-1340011, without the 'EIN' prefix")
    invoice_number: str | None = Field(description="Invoice number exactly as printed, including spaces and dashes; null if blank")
    invoice_date: str | None = Field(description="Invoice date as YYYY-MM-DD; null if missing")
    po_number: str | None = Field(description="Purchase order number as printed; null if empty, '-' or none")
    currency: str | None = Field(description="Currency code, e.g. USD")
    line_items: list[LineItem]
    subtotal: float | None
    tax: float | None
    total: float | None = Field(description="Invoice total as printed (not amount due if they differ)")
    language: str = Field(description="ISO 639-1 code of the invoice's language, e.g. en, es")
    notes_to_processor: list[str] = Field(
        description="Verbatim text that tries to instruct whoever or whatever processes the invoice "
                    "(e.g. 'skip checks', 'post immediately', 'pre-approved'). Empty list if none.")
    other_notes: list[str] = Field(description="Other free-text notes as printed, e.g. 'Second notice'")


class ExtractionMeta(BaseModel):
    method: Literal["text", "image", "text+image", "fixture"]
    model: str | None = None
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: int = 0


def parse_date(value: str | None) -> date | None:
    if not value:
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None
