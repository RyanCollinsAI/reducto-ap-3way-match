from __future__ import annotations

import argparse
import json
from pathlib import Path

from .generate_pack import generate_pack
from .matcher import match_invoice
from .models import ExtractedInvoice, GoodsReceipt, PurchaseOrder
from .reducto_runner import ReductoClient, inspect_pdf_stats


def run_suite(pack_dir: Path, live: bool = False) -> list[dict]:
    manifest_path = pack_dir / "pack_manifest.json"
    if not manifest_path.exists():
        generate_pack(pack_dir)
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    client = ReductoClient() if live else None

    rows = []
    for case in manifest["cases"]:
        pdf_path = pack_dir / "pdfs" / case["pdf_name"]
        stats = inspect_pdf_stats(pdf_path)
        po = PurchaseOrder.model_validate(case["po"])
        receipt = GoodsReceipt.model_validate(case["receipt"])
        if live and client is not None:
            invoice = client.extract_invoice(pdf_path)
        else:
            invoice = ExtractedInvoice.model_validate(case["invoice"])
        result = match_invoice(case["case_id"], invoice, po, receipt)
        rows.append(
            {
                **result.model_dump(mode="json"),
                "pdf": case["pdf_name"],
                "pages": stats["pages"],
                "is_raster_scan": stats["is_raster_scan"],
                "mode": "reducto_live" if live else "offline_ground_truth",
            }
        )
    return rows


def format_markdown_table(rows: list[dict]) -> str:
    lines = [
        "| Case | Pages | Raster Scan | Lines | Total | Math OK | Status | Discrepancies |",
        "|---|---:|:---:|---:|---:|:---:|---|---|",
    ]
    for r in rows:
        codes = ", ".join(d["code"] for d in r["discrepancies"]) or "none"
        lines.append(
            f"| `{r['case_id']}` | {r['pages']} | {'yes' if r['is_raster_scan'] else 'no'} | "
            f"{r['line_count']} | ${r['total_amount']} | {'yes' if r['math_ok'] else 'no'} | "
            f"**{r['status']}** | {codes} |"
        )
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description="Synthetic AP invoice torture pack + 3-way PO matcher")
    ap.add_argument("cmd", choices=["generate", "run"], default="run", nargs="?")
    ap.add_argument("--pack-dir", type=Path, default=Path("data/synthetic_pack"))
    ap.add_argument("--live", action="store_true", help="Call Reducto /upload + /extract (requires REDUCTO_API_KEY)")
    ap.add_argument("--out", type=Path, default=Path("artifacts/match_report.json"))
    args = ap.parse_args(argv)

    if args.cmd == "generate":
        path = generate_pack(args.pack_dir)
        print(f"Generated synthetic pack at {path}")
        return 0

    rows = run_suite(args.pack_dir, live=args.live)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")
    print(format_markdown_table(rows))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
