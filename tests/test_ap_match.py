from __future__ import annotations

import json
from decimal import Decimal
from pathlib import Path

import httpx
import pytest

from ap_match.cli import format_markdown_table, run_suite
from ap_match.generate_pack import generate_pack
from ap_match.matcher import match_invoice, normalize_sku
from ap_match.models import ExtractedInvoice, GoodsReceipt, MatchStatus, PurchaseOrder
from ap_match.reducto_runner import ReductoClient, inspect_pdf_stats


def test_generate_pack_produces_six_valid_pdfs(tmp_path: Path) -> None:
    manifest_path = generate_pack(tmp_path)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert len(manifest["cases"]) == 6

    stats = {}
    for case in manifest["cases"]:
        pdf = tmp_path / "pdfs" / case["pdf_name"]
        assert pdf.exists() and pdf.stat().st_size > 1000
        stats[case["case_id"]] = inspect_pdf_stats(pdf)

    assert stats["02_skewed_scan_noise"]["is_raster_scan"] is True
    assert stats["03_multipage_split_table"]["pages"] == 2
    assert stats["01_clean_baseline"]["pages"] == 1


def test_offline_suite_verdicts_across_all_six_cases(tmp_path: Path) -> None:
    rows = run_suite(tmp_path, live=False)
    by_id = {r["case_id"]: r for r in rows}

    assert by_id["01_clean_baseline"]["status"] == MatchStatus.AUTO_APPROVE.value
    assert by_id["02_skewed_scan_noise"]["status"] == MatchStatus.AUTO_APPROVE.value
    assert by_id["03_multipage_split_table"]["status"] == MatchStatus.AUTO_APPROVE.value
    assert by_id["03_multipage_split_table"]["line_count"] == 14
    assert by_id["04_merged_sku_freight_tax_split"]["status"] == MatchStatus.AUTO_APPROVE.value

    var = by_id["05_partial_backorder_variance"]
    assert var["status"] == MatchStatus.NEEDS_REVIEW.value
    codes = {d["code"] for d in var["discrepancies"]}
    assert {"UNIT_PRICE_VARIANCE", "QTY_RECEIPT_MISMATCH"}.issubset(codes)

    cm = by_id["06_negative_credit_memo"]
    assert cm["status"] == MatchStatus.CREDIT_MEMO.value
    assert Decimal(cm["total_amount"]) == Decimal("-1420.00")

    table = format_markdown_table(rows)
    assert "05_partial_backorder_variance" in table
    assert "QTY_RECEIPT_MISMATCH" in table


def test_arithmetic_mismatch_and_missing_po_rejected(tmp_path: Path) -> None:
    manifest = json.loads(generate_pack(tmp_path).read_text(encoding="utf-8"))
    case = manifest["cases"][0]
    inv = ExtractedInvoice.model_validate(case["invoice"])
    po = PurchaseOrder.model_validate(case["po"])
    rcv = GoodsReceipt.model_validate(case["receipt"])

    missing = match_invoice("missing_po", inv, None, None)
    assert missing.status == MatchStatus.MISSING_PO

    tampered = inv.model_copy(update={"total_amount": Decimal("9999.00")})
    bad_math = match_invoice("bad_math", tampered, po, rcv)
    assert bad_math.math_ok is False
    assert bad_math.status == MatchStatus.REJECT_VARIANCE
    assert any(d.code == "GRAND_TOTAL_MISMATCH" for d in bad_math.discrepancies)


def test_one_sku_split_over_two_lines_cannot_overbill(tmp_path: Path) -> None:
    manifest = json.loads(generate_pack(tmp_path).read_text(encoding="utf-8"))
    case = manifest["cases"][0]
    inv = ExtractedInvoice.model_validate(case["invoice"])
    po = PurchaseOrder.model_validate(case["po"])
    rcv = GoodsReceipt.model_validate(case["receipt"])

    # Bill the first line twice, with totals that add up. Each line alone is within the PO.
    first = inv.lines[0]
    doubled = inv.model_copy(
        update={
            "lines": [first, *inv.lines],
            "subtotal": inv.subtotal + first.line_total,
            "total_amount": inv.total_amount + first.line_total,
        }
    )
    result = match_invoice("split_sku", doubled, po, rcv)
    assert result.math_ok is True
    assert result.status == MatchStatus.NEEDS_REVIEW
    assert {"QTY_OVER_PO", "QTY_RECEIPT_MISMATCH"} <= {d.code for d in result.discrepancies}


def test_one_sku_split_over_two_lines_of_every_document_passes(tmp_path: Path) -> None:
    case = json.loads(generate_pack(tmp_path).read_text(encoding="utf-8"))["cases"][0]
    # Double the first line in the invoice, the order and the receipt. All three still agree.
    for doc in ("invoice", "po", "receipt"):
        case[doc]["lines"].insert(0, case[doc]["lines"][0])
    extra = Decimal(case["invoice"]["lines"][0]["line_total"])
    for field in ("subtotal", "total_amount"):
        case["invoice"][field] = str(Decimal(case["invoice"][field]) + extra)

    result = match_invoice(
        "split_everywhere",
        ExtractedInvoice.model_validate(case["invoice"]),
        PurchaseOrder.model_validate(case["po"]),
        GoodsReceipt.model_validate(case["receipt"]),
    )
    assert (result.status, result.discrepancies) == (MatchStatus.AUTO_APPROVE, [])


def test_invoice_without_lines_goes_to_a_person(tmp_path: Path) -> None:
    case = json.loads(generate_pack(tmp_path).read_text(encoding="utf-8"))["cases"][0]
    empty = {**case["invoice"], "lines": [], "subtotal": "0", "freight": "50", "tax": "0", "discount": "0", "total_amount": "50"}
    result = match_invoice(
        "no_lines",
        ExtractedInvoice.model_validate(empty),
        PurchaseOrder.model_validate(case["po"]),
        GoodsReceipt.model_validate(case["receipt"]),
    )
    assert result.status == MatchStatus.NEEDS_REVIEW
    assert [d.code for d in result.discrepancies] == ["NO_LINES"]


def test_normalize_sku_handles_merged_cell_and_blank() -> None:
    assert normalize_sku("cld-770 [EA] - Insulated Blankets") == "CLD-770"
    assert normalize_sku("   ") == ""


def test_reducto_client_upload_and_extract_roundtrip(tmp_path: Path) -> None:
    manifest = json.loads(generate_pack(tmp_path).read_text(encoding="utf-8"))
    case = manifest["cases"][0]
    pdf_path = tmp_path / "pdfs" / case["pdf_name"]

    seen = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append((request.method, request.url.path))
        if request.url.path == "/upload":
            return httpx.Response(200, json={"file_id": "reducto://synthetic-01"})
        if request.url.path == "/extract":
            body = json.loads(request.content.decode("utf-8"))
            assert body["input"] == "reducto://synthetic-01"
            assert "properties" in body["instructions"]["schema"]
            return httpx.Response(200, json={"result": case["invoice"]})
        return httpx.Response(404)

    mock_http = httpx.Client(transport=httpx.MockTransport(handler))
    client = ReductoClient(api_key="test-key", base_url="https://api.example.test", client=mock_http)
    extracted = client.extract_invoice(pdf_path)
    assert extracted.invoice_number == case["invoice"]["invoice_number"]
    assert seen == [("POST", "/upload"), ("POST", "/extract")]
