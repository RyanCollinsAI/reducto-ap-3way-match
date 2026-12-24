# reducto-ap-3way-match

Checks a supplier invoice against its purchase order and its goods receipt, and says if it can be approved or if a person must look at it.
Accounting teams call this a 3-way match.
The repo also has six made-up invoice PDFs that are hard to read on purpose, for anyone who tests document extraction.

The check is plain Python with fixed rules. No language model decides whether an invoice passes.
Reading a real PDF is a separate, optional step that uses the [Reducto](https://reducto.ai) API.

Every vendor, item, price and order number here is invented.

## The six cases

| Case | What makes it hard | Result |
|---|---|---|
| `01_clean_baseline` | Nothing. It should pass. | `AUTO_APPROVE` |
| `02_skewed_scan_noise` | A rotated, noisy scan with no text layer | `AUTO_APPROVE` |
| `03_multipage_split_table` | A 14-line table split over two pages | `AUTO_APPROVE` |
| `04_merged_sku_freight_tax_split` | Item code, unit and description in one cell; freight, tax and discount in the footer | `AUTO_APPROVE` |
| `05_partial_backorder_variance` | Fewer units received than billed, at a higher price than ordered | `NEEDS_REVIEW` |
| `06_negative_credit_memo` | A credit note with a negative total | `CREDIT_MEMO` |

**These results test the matching rules, not PDF reading.**
The offline run takes the invoice data from [`pack_manifest.json`](data/synthetic_pack/pack_manifest.json), the same data the PDFs were drawn from.
The full output is in [`results/offline_run.json`](results/offline_run.json).

## Run it

```bash
pip install -e ".[dev]"

python -m ap_match.cli run        # match the six cases, print a table, write artifacts/match_report.json
python -m ap_match.cli generate   # draw the PDFs again
pytest -q
```

To read the PDFs with Reducto instead (this uses your Reducto credits):

```bash
export REDUCTO_API_KEY="your-key"
python -m ap_match.cli run --live
```

## What it checks

1. **The math.** Quantity times price equals each line total, the lines add up to the subtotal, and subtotal plus freight and tax minus discount equals the total. The tolerance is $0.02.
2. **The price.** A unit price may differ from the order by $0.02 or 1%, whichever is larger. If the order lists one item at two prices, the lower one counts, so a person checks the other.
3. **The quantity.** The billed quantity may not be more than what was ordered or what was received. Lines with the same item code are added up first in all three documents.
4. **The freight.** It may not be over the cap on the purchase order. A cap of 0 means there is no cap.
5. **Credit notes.** They go to a person and are never posted as a normal bill.

An invoice with no lines also goes to a person.
One failed check is enough to stop automatic approval.

## Tests

Eight tests cover the six cases, broken totals, a missing purchase order, an item on two lines, an empty invoice, messy item codes, and the Reducto client.
The Reducto test uses fake HTTP answers, so no test needs a key.

## What it does not do

- It does not compare the supplier name, the currency or the unit of measure.
- The Reducto request follows their current docs, but this repo has no record of a live run. There are no live results here, so this repo makes no claim about how well any service reads these PDFs.
- It looks at one invoice at a time. It does not remember earlier invoices, so it cannot catch the same invoice sent twice.
- It does not connect to an accounting system. It only builds the data that you would post.

MIT, see [LICENSE](LICENSE).
