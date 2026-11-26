from __future__ import annotations

import json
import random
from decimal import Decimal
from io import BytesIO
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.units import inch
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas


def _money(val: Decimal) -> str:
    if val < 0:
        return f"(${abs(val):,.2f})"
    return f"${val:,.2f}"


def _draw_header(
    c: canvas.Canvas,
    vendor: str,
    title: str,
    inv_no: str,
    inv_date: str,
    po_no: str,
    page_label: str = "Page 1 of 1",
) -> float:
    w, h = letter
    c.setFont("Helvetica-Bold", 15)
    c.drawString(0.65 * inch, h - 0.75 * inch, vendor)
    c.setFont("Helvetica-Bold", 13)
    c.drawRightString(w - 0.65 * inch, h - 0.75 * inch, title)

    c.setFont("Helvetica", 9.5)
    c.drawString(0.65 * inch, h - 1.0 * inch, "1400 Harbor Industrial Way, Oakland, CA 94607")
    c.drawRightString(w - 0.65 * inch, h - 1.0 * inch, f"Doc #: {inv_no}")
    c.drawRightString(w - 0.65 * inch, h - 1.18 * inch, f"Date: {inv_date}")
    c.drawRightString(w - 0.65 * inch, h - 1.36 * inch, f"PO #: {po_no}")
    c.drawRightString(w - 0.65 * inch, h - 1.54 * inch, page_label)

    c.setStrokeColor(colors.HexColor("#444444"))
    c.line(0.65 * inch, h - 1.7 * inch, w - 0.65 * inch, h - 1.7 * inch)
    return h - 1.95 * inch


def _draw_standard_pdf(path: Path, spec: dict, merged_sku_col: bool = False) -> None:
    c = canvas.Canvas(str(path), pagesize=letter)
    w, _ = letter
    title = "CREDIT MEMO" if spec["document_type"] == "credit_memo" else "VENDOR INVOICE"
    lines = spec["lines"]
    per_page = 9 if len(lines) > 10 else len(lines)
    chunks = [lines[i : i + per_page] for i in range(0, len(lines), per_page)]
    total_pages = len(chunks)

    for idx, chunk in enumerate(chunks, 1):
        y = _draw_header(
            c,
            spec["vendor_name"],
            title,
            spec["invoice_number"],
            spec["invoice_date"],
            spec["po_number"],
            page_label=f"Page {idx} of {total_pages}",
        )
        c.setFont("Helvetica-Bold", 9)
        if merged_sku_col:
            c.drawString(0.65 * inch, y, "SKU / UOM / DESCRIPTION")
            c.drawRightString(5.55 * inch, y, "QTY")
            c.drawRightString(6.55 * inch, y, "UNIT")
            c.drawRightString(7.75 * inch, y, "EXTENDED")
        else:
            c.drawString(0.65 * inch, y, "SKU")
            c.drawString(1.65 * inch, y, "DESCRIPTION")
            c.drawString(4.65 * inch, y, "UOM")
            c.drawRightString(5.55 * inch, y, "QTY")
            c.drawRightString(6.55 * inch, y, "UNIT")
            c.drawRightString(7.75 * inch, y, "EXTENDED")
        y -= 0.14 * inch
        c.line(0.65 * inch, y, w - 0.65 * inch, y)
        y -= 0.2 * inch

        c.setFont("Helvetica", 9)
        for row in chunk:
            qty = Decimal(str(row["quantity"]))
            up = Decimal(str(row["unit_price"]))
            lt = Decimal(str(row["line_total"]))
            if merged_sku_col:
                merged = f"{row['sku']} [{row['uom']}] - {row['description']}"
                c.drawString(0.65 * inch, y, merged[:64])
            else:
                c.drawString(0.65 * inch, y, row["sku"])
                c.drawString(1.65 * inch, y, row["description"][:42])
                c.drawString(4.65 * inch, y, row["uom"])
            c.drawRightString(5.55 * inch, y, str(qty))
            c.drawRightString(6.55 * inch, y, _money(up))
            c.drawRightString(7.75 * inch, y, _money(lt))
            y -= 0.24 * inch

        if idx < total_pages:
            c.setFont("Helvetica-Oblique", 8.5)
            c.drawRightString(7.75 * inch, 0.75 * inch, "Continued on next page...")
            c.showPage()
        else:
            y -= 0.18 * inch
            c.line(4.8 * inch, y + 0.1 * inch, 7.75 * inch, y + 0.1 * inch)
            totals = [
                ("Subtotal", Decimal(str(spec["subtotal"]))),
                ("Freight & Handling", Decimal(str(spec["freight"]))),
                ("Sales Tax", Decimal(str(spec["tax"]))),
                ("Early-Pay Discount", -Decimal(str(spec["discount"]))),
            ]
            for label, val in totals:
                if val != 0 or label == "Subtotal":
                    c.setFont("Helvetica", 9.5)
                    c.drawString(4.9 * inch, y, label)
                    c.drawRightString(7.75 * inch, y, _money(val))
                    y -= 0.22 * inch
            c.setFont("Helvetica-Bold", 10.5)
            c.drawString(4.9 * inch, y, "TOTAL DUE" if spec["document_type"] == "invoice" else "TOTAL CREDIT")
            c.drawRightString(7.75 * inch, y, _money(Decimal(str(spec["total_amount"]))))
            c.showPage()
    c.save()


def _draw_skewed_scan_pdf(path: Path, spec: dict) -> None:
    """Render invoice onto a raster bitmap, add scanner noise, rotate +3.2 deg, embed into PDF."""
    img = Image.new("L", (1275, 1650), color=247)
    draw = ImageDraw.Draw(img)
    font_lg = ImageFont.load_default()
    draw.rectangle([70, 70, 1205, 1580], outline=185, width=2)
    draw.text((100, 105), f"{spec['vendor_name']}  |  SCANNED VENDOR INVOICE", fill=25, font=font_lg)
    draw.text((100, 145), f"Invoice: {spec['invoice_number']}   Date: {spec['invoice_date']}   PO: {spec['po_number']}", fill=30, font=font_lg)
    draw.line([(95, 185), (1180, 185)], fill=120, width=2)
    draw.text((100, 205), "SKU            DESCRIPTION                          UOM    QTY      UNIT       EXTENDED", fill=20, font=font_lg)
    y = 245
    for row in spec["lines"]:
        line = (
            f"{row['sku']:<14} {row['description'][:34]:<36} {row['uom']:<5} "
            f"{str(row['quantity']):>5}   {_money(Decimal(str(row['unit_price']))):>8}   {_money(Decimal(str(row['line_total']))):>10}"
        )
        draw.text((100, y), line, fill=35, font=font_lg)
        y += 38
    draw.line([(650, y + 20), (1180, y + 20)], fill=130, width=2)
    draw.text((660, y + 40), f"Subtotal: {_money(Decimal(str(spec['subtotal'])))}", fill=25, font=font_lg)
    draw.text((660, y + 72), f"Freight:  {_money(Decimal(str(spec['freight'])))}", fill=25, font=font_lg)
    draw.text((660, y + 104), f"Tax:      {_money(Decimal(str(spec['tax'])))}", fill=25, font=font_lg)
    draw.text((660, y + 142), f"TOTAL:    {_money(Decimal(str(spec['total_amount'])))}", fill=10, font=font_lg)

    rng = random.Random(20261125)
    px = img.load()
    for _ in range(9000):
        x0 = rng.randint(0, img.width - 1)
        y0 = rng.randint(0, img.height - 1)
        px[x0, y0] = rng.choice([150, 195, 255])

    rotated = img.rotate(3.2, resample=Image.Resampling.BICUBIC, expand=False, fillcolor=242)
    buf = BytesIO()
    rotated.save(buf, format="PNG")
    buf.seek(0)

    c = canvas.Canvas(str(path), pagesize=letter)
    c.drawImage(ImageReader(buf), 0, 0, width=letter[0], height=letter[1])
    c.showPage()
    c.save()


def build_synthetic_pack() -> dict:
    """Return 6 100%-synthetic torture cases with ground-truth POs, receipts, and invoices."""
    cases = [
        {
            "case_id": "01_clean_baseline",
            "pdf_name": "01_clean_baseline.pdf",
            "render_mode": "standard",
            "notes": "Clean 1-page invoice matching PO and warehouse receipt exactly.",
            "po": {
                "po_number": "PO-2026-8801",
                "vendor_name": "Northstar Industrial Packaging LLC",
                "expected_freight_cap": "125.00",
                "lines": [
                    {"sku": "PKG-4410", "description": "Corrugated Master Cartons 18x14x12", "uom": "CS", "ordered_qty": "120", "unit_price": "14.50", "gl_account": "5120-PACKAGING"},
                    {"sku": "PKG-4492", "description": "Moisture Barrier Pallet Liners", "uom": "BOX", "ordered_qty": "40", "unit_price": "28.00", "gl_account": "5120-PACKAGING"},
                ],
            },
            "receipt": {
                "receipt_number": "RCV-9901",
                "po_number": "PO-2026-8801",
                "received_date": "2026-11-18",
                "lines": [
                    {"sku": "PKG-4410", "received_qty": "120"},
                    {"sku": "PKG-4492", "received_qty": "40"},
                ],
            },
            "invoice": {
                "document_type": "invoice",
                "vendor_name": "Northstar Industrial Packaging LLC",
                "invoice_number": "INV-NS-70412",
                "invoice_date": "2026-11-19",
                "po_number": "PO-2026-8801",
                "currency": "USD",
                "lines": [
                    {"sku": "PKG-4410", "description": "Corrugated Master Cartons 18x14x12", "uom": "CS", "quantity": "120", "unit_price": "14.50", "line_total": "1740.00"},
                    {"sku": "PKG-4492", "description": "Moisture Barrier Pallet Liners", "uom": "BOX", "quantity": "40", "unit_price": "28.00", "line_total": "1120.00"},
                ],
                "subtotal": "2860.00",
                "freight": "110.00",
                "tax": "0.00",
                "discount": "0.00",
                "total_amount": "2970.00",
            },
        },
        {
            "case_id": "02_skewed_scan_noise",
            "pdf_name": "02_skewed_scan_noise.pdf",
            "render_mode": "skewed_scan",
            "notes": "Rotated +3.2 deg rasterized scan with salt-and-pepper noise.",
            "po": {
                "po_number": "PO-2026-8802",
                "vendor_name": "Sierra Valve & Controls Inc.",
                "expected_freight_cap": "85.00",
                "lines": [
                    {"sku": "VLV-209", "description": "316SS Pneumatic Actuator Valve 2in", "uom": "EA", "ordered_qty": "6", "unit_price": "340.00", "gl_account": "5310-MAINT"},
                    {"sku": "GSK-882", "description": "PTFE Sanitary Flange Gasket Kit", "uom": "BOX", "ordered_qty": "12", "unit_price": "42.50", "gl_account": "5310-MAINT"},
                ],
            },
            "receipt": {
                "receipt_number": "RCV-9902",
                "po_number": "PO-2026-8802",
                "received_date": "2026-11-17",
                "lines": [
                    {"sku": "VLV-209", "received_qty": "6"},
                    {"sku": "GSK-882", "received_qty": "12"},
                ],
            },
            "invoice": {
                "document_type": "invoice",
                "vendor_name": "Sierra Valve & Controls Inc.",
                "invoice_number": "INV-SV-33108",
                "invoice_date": "2026-11-18",
                "po_number": "PO-2026-8802",
                "currency": "USD",
                "lines": [
                    {"sku": "VLV-209", "description": "316SS Pneumatic Actuator Valve 2in", "uom": "EA", "quantity": "6", "unit_price": "340.00", "line_total": "2040.00"},
                    {"sku": "GSK-882", "description": "PTFE Sanitary Flange Gasket Kit", "uom": "BOX", "quantity": "12", "unit_price": "42.50", "line_total": "510.00"},
                ],
                "subtotal": "2550.00",
                "freight": "75.00",
                "tax": "210.38",
                "discount": "0.00",
                "total_amount": "2835.38",
            },
        },
        {
            "case_id": "03_multipage_split_table",
            "pdf_name": "03_multipage_split_table.pdf",
            "render_mode": "standard",
            "notes": "2-page invoice splitting a 14-line MRO parts table across pages.",
            "po": {
                "po_number": "PO-2026-8803",
                "vendor_name": "Bayview MRO Distributors",
                "expected_freight_cap": "150.00",
                "lines": [
                    {
                        "sku": f"MRO-{100 + i}",
                        "description": f"Conveyor Roller Bearing Assembly Type-{i}",
                        "uom": "EA",
                        "ordered_qty": str(4 + (i % 3)),
                        "unit_price": f"{18 + i * 2}.00",
                        "gl_account": "5310-MAINT",
                    }
                    for i in range(1, 15)
                ],
            },
            "receipt": {
                "receipt_number": "RCV-9903",
                "po_number": "PO-2026-8803",
                "received_date": "2026-11-20",
                "lines": [{"sku": f"MRO-{100 + i}", "received_qty": str(4 + (i % 3))} for i in range(1, 15)],
            },
            "invoice": None,
        },
        {
            "case_id": "04_merged_sku_freight_tax_split",
            "pdf_name": "04_merged_sku_freight_tax_split.pdf",
            "render_mode": "merged_sku",
            "notes": "Merged SKU/UOM/Description column plus freight, tax, and early-pay discount footer.",
            "po": {
                "po_number": "PO-2026-8804",
                "vendor_name": "Cascade Cold-Chain Supply",
                "expected_freight_cap": "220.00",
                "lines": [
                    {"sku": "CLD-770", "description": "Insulated Thermal Pallet Blankets", "uom": "EA", "ordered_qty": "30", "unit_price": "62.00", "gl_account": "5400-LOGISTICS"},
                    {"sku": "CLD-775", "description": "Temp Logger USB-C Single-Use", "uom": "BOX", "ordered_qty": "15", "unit_price": "95.00", "gl_account": "5400-LOGISTICS"},
                ],
            },
            "receipt": {
                "receipt_number": "RCV-9904",
                "po_number": "PO-2026-8804",
                "received_date": "2026-11-20",
                "lines": [
                    {"sku": "CLD-770", "received_qty": "30"},
                    {"sku": "CLD-775", "received_qty": "15"},
                ],
            },
            "invoice": {
                "document_type": "invoice",
                "vendor_name": "Cascade Cold-Chain Supply",
                "invoice_number": "INV-CC-51209",
                "invoice_date": "2026-11-21",
                "po_number": "PO-2026-8804",
                "currency": "USD",
                "lines": [
                    {"sku": "CLD-770", "description": "Insulated Thermal Pallet Blankets", "uom": "EA", "quantity": "30", "unit_price": "62.00", "line_total": "1860.00"},
                    {"sku": "CLD-775", "description": "Temp Logger USB-C Single-Use", "uom": "BOX", "quantity": "15", "unit_price": "95.00", "line_total": "1425.00"},
                ],
                "subtotal": "3285.00",
                "freight": "215.00",
                "tax": "271.01",
                "discount": "65.70",
                "total_amount": "3705.31",
            },
        },
        {
            "case_id": "05_partial_backorder_variance",
            "pdf_name": "05_partial_backorder_variance.pdf",
            "render_mode": "standard",
            "notes": "Invoice bills full 500 qty when warehouse received 350 (150 backordered) plus +$0.45 unit price creep.",
            "po": {
                "po_number": "PO-2026-8805",
                "vendor_name": "Pacific Corrugated Co.",
                "expected_freight_cap": "180.00",
                "lines": [
                    {"sku": "COR-901", "description": "Heavy-Wall Bulk Gaylord Totes", "uom": "EA", "ordered_qty": "500", "unit_price": "11.00", "gl_account": "5120-PACKAGING"},
                ],
            },
            "receipt": {
                "receipt_number": "RCV-9905",
                "po_number": "PO-2026-8805",
                "received_date": "2026-11-21",
                "lines": [
                    {"sku": "COR-901", "received_qty": "350"},
                ],
            },
            "invoice": {
                "document_type": "invoice",
                "vendor_name": "Pacific Corrugated Co.",
                "invoice_number": "INV-PC-88410",
                "invoice_date": "2026-11-22",
                "po_number": "PO-2026-8805",
                "currency": "USD",
                "lines": [
                    {"sku": "COR-901", "description": "Heavy-Wall Bulk Gaylord Totes", "uom": "EA", "quantity": "500", "unit_price": "11.45", "line_total": "5725.00"},
                ],
                "subtotal": "5725.00",
                "freight": "180.00",
                "tax": "0.00",
                "discount": "0.00",
                "total_amount": "5905.00",
            },
        },
        {
            "case_id": "06_negative_credit_memo",
            "pdf_name": "06_negative_credit_memo.pdf",
            "render_mode": "standard",
            "notes": "Negative credit memo reversing damaged pallet return with parenthesized currency.",
            "po": {
                "po_number": "PO-2026-8806",
                "vendor_name": "Redwood Logistics Group",
                "expected_freight_cap": "0.00",
                "lines": [
                    {"sku": "PLT-305", "description": "Heat-Treated 48x40 Hardwood Pallets", "uom": "EA", "ordered_qty": "200", "unit_price": "17.75", "gl_account": "5400-LOGISTICS"},
                ],
            },
            "receipt": {
                "receipt_number": "RCV-9906",
                "po_number": "PO-2026-8806",
                "received_date": "2026-11-19",
                "lines": [
                    {"sku": "PLT-305", "received_qty": "120"},
                ],
            },
            "invoice": {
                "document_type": "credit_memo",
                "vendor_name": "Redwood Logistics Group",
                "invoice_number": "CM-RL-4419",
                "invoice_date": "2026-11-22",
                "po_number": "PO-2026-8806",
                "currency": "USD",
                "lines": [
                    {"sku": "PLT-305", "description": "Damaged Pallet Return Credit (80 units)", "uom": "EA", "quantity": "-80", "unit_price": "17.75", "line_total": "-1420.00"},
                ],
                "subtotal": "-1420.00",
                "freight": "0.00",
                "tax": "0.00",
                "discount": "0.00",
                "total_amount": "-1420.00",
            },
        },
    ]

    # Populate case 03 invoice deterministically from its 14 PO lines
    c3 = cases[2]
    inv_lines = []
    subtotal = Decimal("0.00")
    for pl in c3["po"]["lines"]:
        qty = Decimal(pl["ordered_qty"])
        up = Decimal(pl["unit_price"])
        lt = (qty * up).quantize(Decimal("0.01"))
        subtotal += lt
        inv_lines.append(
            {
                "sku": pl["sku"],
                "description": pl["description"],
                "uom": pl["uom"],
                "quantity": str(qty),
                "unit_price": str(up),
                "line_total": str(lt),
            }
        )
    freight = Decimal("140.00")
    c3["invoice"] = {
        "document_type": "invoice",
        "vendor_name": c3["po"]["vendor_name"],
        "invoice_number": "INV-BM-61904",
        "invoice_date": "2026-11-21",
        "po_number": c3["po"]["po_number"],
        "currency": "USD",
        "lines": inv_lines,
        "subtotal": str(subtotal),
        "freight": str(freight),
        "tax": "0.00",
        "discount": "0.00",
        "total_amount": str((subtotal + freight).quantize(Decimal("0.01"))),
    }
    return {"cases": cases}


def generate_pack(out_dir: Path) -> Path:
    out_dir.mkdir(parents=True, exist_ok=True)
    pdfs_dir = out_dir / "pdfs"
    pdfs_dir.mkdir(parents=True, exist_ok=True)
    pack = build_synthetic_pack()
    for case in pack["cases"]:
        pdf_path = pdfs_dir / case["pdf_name"]
        mode = case["render_mode"]
        if mode == "skewed_scan":
            _draw_skewed_scan_pdf(pdf_path, case["invoice"])
        elif mode == "merged_sku":
            _draw_standard_pdf(pdf_path, case["invoice"], merged_sku_col=True)
        else:
            _draw_standard_pdf(pdf_path, case["invoice"], merged_sku_col=False)
    manifest_path = out_dir / "pack_manifest.json"
    manifest_path.write_text(json.dumps(pack, indent=2) + "\n", encoding="utf-8")
    return manifest_path
