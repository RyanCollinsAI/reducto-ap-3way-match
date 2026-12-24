from __future__ import annotations

import os
from pathlib import Path
from typing import Any

import httpx
import pymupdf

from .models import ExtractedInvoice

DEFAULT_BASE_URL = "https://platform.reducto.ai"


class ReductoClient:
    """Thin REST client for Reducto /upload -> /extract using strict Pydantic JSON schema."""

    def __init__(
        self,
        api_key: str | None = None,
        base_url: str | None = None,
        client: httpx.Client | None = None,
    ) -> None:
        self.api_key = api_key or os.environ.get("REDUCTO_API_KEY", "").strip()
        self.base_url = (base_url or os.environ.get("REDUCTO_BASE_URL") or DEFAULT_BASE_URL).rstrip("/")
        self._client = client

    def _headers(self) -> dict[str, str]:
        if not self.api_key:
            raise RuntimeError("REDUCTO_API_KEY is not set; run without --live to skip the API.")
        return {"Authorization": f"Bearer {self.api_key}"}

    def upload_pdf(self, pdf_path: Path) -> str:
        """Upload a local PDF and return the Reducto file_id / document_url."""
        close_after = self._client is None
        client = self._client or httpx.Client(timeout=60.0)
        try:
            with pdf_path.open("rb") as fh:
                resp = client.post(
                    f"{self.base_url}/upload",
                    headers=self._headers(),
                    files={"file": (pdf_path.name, fh, "application/pdf")},
                )
            resp.raise_for_status()
            payload = resp.json()
            return str(payload.get("file_id") or payload["url"])
        finally:
            if close_after:
                client.close()

    def extract_invoice(self, pdf_path: Path) -> ExtractedInvoice:
        """Run Reducto /extract on an uploaded PDF using ExtractedInvoice JSON schema."""
        file_ref = self.upload_pdf(pdf_path)
        body: dict[str, Any] = {
            "input": file_ref,
            "instructions": {
                "schema": ExtractedInvoice.model_json_schema(),
                "system_prompt": (
                    "Extract every invoice line item, SKU, unit of measure, subtotal, freight, tax, "
                    "discount, and total_amount exactly. Preserve negative signs for credit memos."
                ),
            },
        }
        close_after = self._client is None
        client = self._client or httpx.Client(timeout=120.0)
        try:
            resp = client.post(
                f"{self.base_url}/extract",
                headers={**self._headers(), "Content-Type": "application/json"},
                json=body,
            )
            resp.raise_for_status()
            data = resp.json()
            extracted = data.get("result") or data.get("extracted") or data
            if isinstance(extracted, list):
                extracted = extracted[0]
            return ExtractedInvoice.model_validate(extracted)
        finally:
            if close_after:
                client.close()


def inspect_pdf_stats(pdf_path: Path) -> dict[str, Any]:
    """Quick local PDF metadata check (page count + text layer presence) via PyMuPDF."""
    doc = pymupdf.open(pdf_path)
    try:
        text_chars = sum(len(page.get_text("text").strip()) for page in doc)
        return {
            "pages": doc.page_count,
            "text_chars": text_chars,
            "is_raster_scan": text_chars == 0,
        }
    finally:
        doc.close()
