# reducto-ap-3way-match

A synthetic Accounts Payable vendor invoice torture pack paired with a deterministic 3-way PO and goods-receipt matcher wired for Reducto (`/upload` + `/extract`).

Built from the invoice edge cases that break real ERP automation pipelines: multi-page split line-item tables, rotated grayscale scans with noise, merged SKU/UOM cells, split freight/tax/discount footers, partial warehouse backorders with unit-price creep, and negative credit memos.
All 6 PDFs, vendors, SKUs, and POs are 100% synthetic.

## Torture Pack Cases & Verified Output

Running `py -m ap_match.cli run` generates all 6 synthetic PDFs under `data/synthetic_pack/pdfs/` and runs the deterministic 3-way matcher against `pack_manifest.json`:

| Case | Pages | Raster Scan | Lines | Total | Math OK | Status | Discrepancies |
|---|---:|:---:|---:|---:|:---:|---|---|
| `01_clean_baseline` | 1 | no | 2 | $2970.00 | yes | **AUTO_APPROVE** | none |
| `02_skewed_scan_noise` | 1 | yes | 2 | $2835.38 | yes | **AUTO_APPROVE** | none |
| `03_multipage_split_table` | 2 | no | 14 | $2488.00 | yes | **AUTO_APPROVE** | none |
| `04_merged_sku_freight_tax_split` | 1 | no | 2 | $3705.31 | yes | **AUTO_APPROVE** | none |
| `05_partial_backorder_variance` | 1 | no | 1 | $5905.00 | yes | **NEEDS_REVIEW** | `UNIT_PRICE_VARIANCE`, `QTY_RECEIPT_MISMATCH` |
| `06_negative_credit_memo` | 1 | no | 1 | $-1420.00 | yes | **CREDIT_MEMO** | none |

## Quickstart

```bash
pip install -e ".[dev]"

# 1. Generate the 6 synthetic PDFs (ready to upload to parsejudge.com too)
python -m ap_match.cli generate

# 2. Run the 3-way PO + receipt matcher offline
python -m ap_match.cli run

# 3. Run live extraction through Reducto /upload + /extract
export REDUCTO_API_KEY="your-key"
python -m ap_match.cli run --live

# 4. Run tests (5/5 passing, including mocked Reducto HTTP round-trip)
pytest -q
```

## What the 3-Way Matcher Checks

1. **Line and footer arithmetic (`matcher.py`):** verifies `quantity * unit_price == line_total`, `sum(lines) == subtotal`, and `subtotal + freight + tax - discount == total_amount` within `$0.02`.
2. **SKU normalization:** strips merged cell suffixes like `CLD-770 [EA] - Insulated...` back to canonical ERP SKU codes.
3. **PO and goods-receipt variance:** enforces 1% / `$0.02` unit-price tolerance, checks `invoiced_qty <= ordered_qty`, checks `invoiced_qty <= received_qty` (catching partial-shipment backorders before money leaves the bank), and enforces PO freight caps.
4. **Credit memo routing:** routes negative totals and credit memos to `CREDIT_MEMO` review instead of posting them as positive payables.

## ParseJudge Comparison

All 6 generated PDFs under `data/synthetic_pack/pdfs/` are clean, self-contained files you can drop directly into [parsejudge.com](https://parsejudge.com) to compare Reducto against LlamaParse, AWS Textract, or Azure Document Intelligence on the exact same invoice layouts.
