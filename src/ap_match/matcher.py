from __future__ import annotations

from decimal import Decimal

from .models import (
    Discrepancy,
    ExtractedInvoice,
    GoodsReceipt,
    MatchResult,
    MatchStatus,
    PurchaseOrder,
)

MONEY_TOL = Decimal("0.02")
PRICE_PCT_TOL = Decimal("0.01")


def normalize_sku(raw: str) -> str:
    """Handle merged SKU/UOM cells like 'CLD-770 [EA] - Insulated...' by taking the leading code."""
    token = raw.strip().upper().split()[0]
    return token.rstrip(",;:")


def match_invoice(
    case_id: str,
    invoice: ExtractedInvoice,
    po: PurchaseOrder | None,
    receipt: GoodsReceipt | None,
) -> MatchResult:
    discrepancies: list[Discrepancy] = []

    # 1. Arithmetic integrity checks
    line_sum = sum((ln.line_total for ln in invoice.lines), Decimal("0.00"))
    math_ok = True
    for ln in invoice.lines:
        expected_lt = (ln.quantity * ln.unit_price).quantize(Decimal("0.01"))
        if abs(expected_lt - ln.line_total) > MONEY_TOL:
            math_ok = False
            discrepancies.append(
                Discrepancy(
                    code="LINE_MATH_MISMATCH",
                    severity="block",
                    sku=normalize_sku(ln.sku),
                    detail=f"qty {ln.quantity} * unit {ln.unit_price} = {expected_lt}, got {ln.line_total}",
                )
            )

    if abs(line_sum - invoice.subtotal) > MONEY_TOL:
        math_ok = False
        discrepancies.append(
            Discrepancy(
                code="SUBTOTAL_MISMATCH",
                severity="block",
                detail=f"sum(lines)={line_sum} != subtotal={invoice.subtotal}",
            )
        )

    expected_total = (invoice.subtotal + invoice.freight + invoice.tax - invoice.discount).quantize(Decimal("0.01"))
    if abs(expected_total - invoice.total_amount) > MONEY_TOL:
        math_ok = False
        discrepancies.append(
            Discrepancy(
                code="GRAND_TOTAL_MISMATCH",
                severity="block",
                detail=f"subtotal+freight+tax-discount={expected_total} != total={invoice.total_amount}",
            )
        )

    # 2. Credit memo routing
    if invoice.document_type == "credit_memo" or invoice.total_amount < 0:
        if invoice.total_amount >= 0:
            discrepancies.append(
                Discrepancy(
                    code="CREDIT_SIGN_ERROR",
                    severity="block",
                    detail="Credit memo must have negative total_amount",
                )
            )
        return MatchResult(
            case_id=case_id,
            invoice_number=invoice.invoice_number,
            po_number=invoice.po_number,
            vendor_name=invoice.vendor_name,
            status=MatchStatus.CREDIT_MEMO if not discrepancies else MatchStatus.REJECT_VARIANCE,
            total_amount=invoice.total_amount,
            line_count=len(invoice.lines),
            math_ok=math_ok,
            discrepancies=discrepancies,
            erp_payload={
                "posting_type": "AP_CREDIT_MEMO",
                "po_number": invoice.po_number,
                "invoice_number": invoice.invoice_number,
                "net_amount": str(invoice.total_amount),
                "requires_ap_review": True,
            },
        )

    # 3. Purchase Order lookup
    if po is None:
        discrepancies.append(
            Discrepancy(
                code="PO_NOT_FOUND",
                severity="block",
                detail=f"Purchase order {invoice.po_number} not found in ERP",
            )
        )
        return MatchResult(
            case_id=case_id,
            invoice_number=invoice.invoice_number,
            po_number=invoice.po_number,
            vendor_name=invoice.vendor_name,
            status=MatchStatus.MISSING_PO,
            total_amount=invoice.total_amount,
            line_count=len(invoice.lines),
            math_ok=math_ok,
            discrepancies=discrepancies,
        )

    po_lines = {normalize_sku(l.sku): l for l in po.lines}
    rcv_lines = {normalize_sku(l.sku): l.received_qty for l in (receipt.lines if receipt else [])}

    if po.expected_freight_cap > 0 and invoice.freight > po.expected_freight_cap + MONEY_TOL:
        discrepancies.append(
            Discrepancy(
                code="FREIGHT_CAP_EXCEEDED",
                severity="warn",
                detail=f"freight {invoice.freight} exceeds PO cap {po.expected_freight_cap}",
            )
        )

    erp_lines = []
    for ln in invoice.lines:
        sku = normalize_sku(ln.sku)
        pl = po_lines.get(sku)
        if pl is None:
            discrepancies.append(
                Discrepancy(
                    code="UNKNOWN_PO_SKU",
                    severity="block",
                    sku=sku,
                    detail=f"SKU {sku} is not on {po.po_number}",
                )
            )
            continue

        # Unit price variance check (1% or $0.02 tolerance)
        price_diff = abs(ln.unit_price - pl.unit_price)
        pct_diff = (price_diff / pl.unit_price) if pl.unit_price else Decimal("0")
        if price_diff > MONEY_TOL and pct_diff > PRICE_PCT_TOL:
            discrepancies.append(
                Discrepancy(
                    code="UNIT_PRICE_VARIANCE",
                    severity="block",
                    sku=sku,
                    detail=f"invoiced {ln.unit_price} vs PO {pl.unit_price} ({pct_diff * 100:.2f}%)",
                )
            )

        # Ordered quantity check
        if ln.quantity > pl.ordered_qty:
            discrepancies.append(
                Discrepancy(
                    code="QTY_OVER_PO",
                    severity="block",
                    sku=sku,
                    detail=f"invoiced qty {ln.quantity} > PO ordered {pl.ordered_qty}",
                )
            )

        # 3-way warehouse receipt check
        if receipt is None:
            discrepancies.append(
                Discrepancy(
                    code="MISSING_RECEIPT",
                    severity="block",
                    sku=sku,
                    detail=f"No goods receipt recorded for {po.po_number}",
                )
            )
        else:
            rcv_qty = rcv_lines.get(sku, Decimal("0"))
            if ln.quantity > rcv_qty:
                discrepancies.append(
                    Discrepancy(
                        code="QTY_RECEIPT_MISMATCH",
                        severity="block",
                        sku=sku,
                        detail=f"invoiced qty {ln.quantity} > warehouse received {rcv_qty} (backorder {ln.quantity - rcv_qty})",
                    )
                )

        erp_lines.append(
            {
                "sku": sku,
                "gl_account": pl.gl_account,
                "quantity": str(ln.quantity),
                "unit_price": str(ln.unit_price),
                "line_total": str(ln.line_total),
            }
        )

    blocks = [d for d in discrepancies if d.severity == "block"]
    if blocks:
        status = MatchStatus.NEEDS_REVIEW if math_ok else MatchStatus.REJECT_VARIANCE
    elif discrepancies:
        status = MatchStatus.NEEDS_REVIEW
    else:
        status = MatchStatus.AUTO_APPROVE

    return MatchResult(
        case_id=case_id,
        invoice_number=invoice.invoice_number,
        po_number=invoice.po_number,
        vendor_name=invoice.vendor_name,
        status=status,
        total_amount=invoice.total_amount,
        line_count=len(invoice.lines),
        math_ok=math_ok,
        discrepancies=discrepancies,
        erp_payload={
            "posting_type": "AP_PO_INVOICE",
            "po_number": invoice.po_number,
            "invoice_number": invoice.invoice_number,
            "invoice_date": invoice.invoice_date,
            "freight": str(invoice.freight),
            "tax": str(invoice.tax),
            "discount": str(invoice.discount),
            "total_amount": str(invoice.total_amount),
            "auto_post": status == MatchStatus.AUTO_APPROVE,
            "lines": erp_lines,
        },
    )
