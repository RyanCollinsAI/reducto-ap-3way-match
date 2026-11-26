from __future__ import annotations

from decimal import Decimal
from enum import Enum
from typing import Literal

from pydantic import BaseModel, Field, field_validator


class MatchStatus(str, Enum):
    AUTO_APPROVE = "AUTO_APPROVE"
    NEEDS_REVIEW = "NEEDS_REVIEW"
    CREDIT_MEMO = "CREDIT_MEMO"
    REJECT_VARIANCE = "REJECT_VARIANCE"
    MISSING_PO = "MISSING_PO"


class InvoiceLine(BaseModel):
    sku: str = Field(..., description="Vendor or buyer item SKU code, e.g. PKG-4410")
    description: str = Field(..., description="Plain line item description")
    uom: str = Field(default="EA", description="Unit of measure (EA, CS, PLT, BOX, LB)")
    quantity: Decimal = Field(..., description="Invoiced quantity (negative for credit memos)")
    unit_price: Decimal = Field(..., description="Unit price in USD")
    line_total: Decimal = Field(..., description="Extended line total (quantity * unit_price)")

    @field_validator("sku", "uom", mode="before")
    @classmethod
    def _clean_code(cls, value: str) -> str:
        return str(value).strip().upper()


class ExtractedInvoice(BaseModel):
    document_type: Literal["invoice", "credit_memo"] = Field(
        default="invoice",
        description="Whether this document is a standard invoice or a credit memo",
    )
    vendor_name: str
    invoice_number: str
    invoice_date: str = Field(..., description="ISO date YYYY-MM-DD")
    po_number: str = Field(..., description="Buyer purchase order number, e.g. PO-2026-8801")
    currency: str = Field(default="USD")
    lines: list[InvoiceLine]
    subtotal: Decimal
    freight: Decimal = Field(default=Decimal("0.00"))
    tax: Decimal = Field(default=Decimal("0.00"))
    discount: Decimal = Field(default=Decimal("0.00"))
    total_amount: Decimal


class POLine(BaseModel):
    sku: str
    description: str
    uom: str = "EA"
    ordered_qty: Decimal
    unit_price: Decimal
    gl_account: str = "5100-MRO"


class PurchaseOrder(BaseModel):
    po_number: str
    vendor_name: str
    expected_freight_cap: Decimal = Decimal("0.00")
    lines: list[POLine]


class ReceiptLine(BaseModel):
    sku: str
    received_qty: Decimal


class GoodsReceipt(BaseModel):
    receipt_number: str
    po_number: str
    received_date: str
    lines: list[ReceiptLine]


class Discrepancy(BaseModel):
    code: str
    severity: Literal["warn", "block"]
    sku: str | None = None
    detail: str


class MatchResult(BaseModel):
    case_id: str
    invoice_number: str
    po_number: str
    vendor_name: str
    status: MatchStatus
    total_amount: Decimal
    line_count: int
    math_ok: bool
    discrepancies: list[Discrepancy] = Field(default_factory=list)
    erp_payload: dict | None = None
