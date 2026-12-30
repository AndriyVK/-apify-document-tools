# Image to Text OCR: Extract Text & Tables from Images & Scans

Extract text from images and scanned PDFs in bulk - screenshots, photos of documents, receipts, scans - with the
confidence and position of every line and word.

- **Images and scanned PDFs.** PNG, JPG, WebP, TIFF (multi-page), GIF, BMP, iPhone HEIC/HEIF, AVIF and PDF pages;
  choose pages like `1-3,5,8-`.
- **Share links work as they are:** Google Drive, Dropbox and GitHub links from the "Copy link" button (access
  "Anyone with the link") - no need to build a direct download URL.
- **38 languages**, several at once: English, Ukrainian, Russian, German, French, Spanish, Italian, Portuguese, Polish,
  Dutch, Czech, Turkish, Arabic, Hebrew, Hindi, Chinese, Japanese, Korean, Vietnamese and more.
- **Structured output.** Plain text with paragraphs, plus lines and (optionally) words with confidence 0-100 and
  bounding boxes in pixels of the original image - ready for highlighting, redaction or data extraction.
- **Tables from scans and photos** - ruled and without rules (invoices, price lists): returned as `tables` (rows of
  cells) and a Markdown table, with numbers kept as printed (`40 530,00`, `2 500`).
- **Receipt OCR and invoice OCR with fields:** switch on `extractFields` and get seller, tax ID, number, date, time,
  currency, net sum, tax, total and IBAN as JSON. The total is checked against other numbers of the page (cash minus
  change, net plus tax, the QR code): `totalConfirmed` tells which totals to trust and which to look at. No extra charge.
- **QR code reader and barcode reader:** `detectCodes` returns every code of the page with its type, text and position -
  QR, Data Matrix and Aztec at any angle; PDF417, EAN, UPC, Code 128, Code 39 and ITF upright, upside down or on their side,
  with a tilt of up to about 10 degrees. No extra charge.
- **QR codes on crumpled receipts:** the Actor has its own decoder for bent paper. It finds the corners of the code, bends
  its grid along the folds and straightens the code before reading. See [the comparison](#qr-codes-on-crumpled-paper).
- **Scan to searchable PDF:** switch on `searchablePdf` and get every file back as a PDF that looks the same, with the
  recognized text under the page - search it with Ctrl+F, select and copy. No extra charge.
- **Several languages done right:** with Ukrainian and Russian together, each page is read with its own language
  first, so letters like `ы`, `ё`, `і` are not lost.
- **Auto-rotate** for pages scanned sideways or upside down; small images are upscaled automatically.
- **Private:** runs on Tesseract inside the Actor - your images are not sent to any third-party OCR service.

## Why this Actor

| | This Actor | Typical alternatives in the Apify Store (Nov 2026) |
|---|---|---|
| **Output** | Text **plus** every line and word with confidence and bounding box | Often plain text only |
| **Tables** | Ruled and borderless tables as rows of cells and Markdown, numbers as printed (`40 530,00`) | Columns read one after another, rows mixed up |
| **Languages** | 38, several at once - incl. Ukrainian, Arabic, Chinese, Japanese, Hindi | Often English-first |
| **Scans** | Scanned PDFs and multi-page TIFFs page by page, auto-rotate | Often images only |
| **Privacy** | OCR runs inside the Actor - images are not sent to Google or other OCR APIs | Several wrap Google Lens |

**Price: from $4 per 1,000 images** ($4.50 on Bronze, $5 on the free plan), with tables, confidence and boxes included and no fee added per image, plus a small start fee per run (see [Pricing](#pricing)).

## Input

```json
{
  "sources": [{ "url": "https://example.com/receipt.jpg" }, { "url": "https://example.com/scan.pdf" }],
  "languages": ["eng", "ukr"],
  "pages": "1-3",
  "layout": "auto",
  "autoRotate": false,
  "searchablePdf": false,
  "includeLines": true,
  "includeWords": false
}
```

| Field | Meaning |
|---|---|
| `sources` | URLs of images or PDFs. Files in your own Apify key-value store work too: set the store's access to "Anyone with ID can read" and use `https://api.apify.com/v2/key-value-stores/<store ID>/records/<key>` (the Actor runs with limited permissions and does not use your token). |
| `languages` | Tesseract codes: `eng`, `ukr`, `rus`, `deu`, `fra`, `spa`, `chi_sim`, `jpn`, `ara`… |
| `pages` | Pages of PDFs and multi-page TIFFs, empty = all |
| `layout` | `auto` (documents, columns), `single-block`, `single-line`, `sparse` (screenshots, receipts, signs) |
| `codeAlphabet` | Alphabet of article codes in scanned tables: `auto`, `latin` or `cyrillic`; set it when you know it |
| `autoRotate` | Detect and fix page orientation before OCR |
| `extractFields` | Find the fields of a receipt or an invoice, see [below](#receipt-and-invoice-fields) |
| `dateOrder` | For `extractFields`: how to read `03/04/2026` - `auto`, `dmy` (3 April) or `mdy` (March 4) |
| `detectCodes` | Read QR codes and barcodes: `codes` with type, text and position |
| `searchablePdf` | Also save every source file as a searchable PDF, link in `pdfUrl` |
| `replaceTextLayer` | For `searchablePdf`: replace the invisible text that a scan already has (old archives often have a bad one) with the new text |
| `minConfidence` | Pages with a lower confidence (0-100) get the status `low_confidence`; empty = 60 |
| `expectedWords` / `absentWords` | Words that must, or must not, be in the result, see [Check in CI](#check-in-ci) |
| `failOnProblems` | Finish the run as FAILED when the check finds problems, after all results are saved. Off by default |
| `includeLines` / `includeWords` | Return lines / words with confidence and bounding box |

## Output

One item per image or PDF page:

```json
{
  "url": "https://example.com/scan.pdf",
  "fileName": "scan.pdf",
  "kind": "pdf",
  "page": 1,
  "totalPages": 3,
  "languages": ["eng", "ukr"],
  "text": "Quarterly Supply Report\n\nThe warehouse in Lviv received 1,240 pallets...",
  "meanConfidence": 95.0,
  "status": "ok",
  "lines": [{ "text": "Quarterly Supply Report", "confidence": 96.3, "bbox": [63, 59, 766, 55] }],
  "width": 2480,
  "height": 3508
}
```

`status` tells pages without text apart, so a check in CI or in a workflow needs one field:

| `status` | Meaning |
|---|---|
| `ok` | Text was read |
| `low_confidence` | `meanConfidence` is below 60 or your `minConfidence`: check the text by eye (also in `warnings`) |
| `unread` | The page is not blank, but no text came out: a picture, a very dark or blurred photo (also in `warnings`) |
| `blank` | An empty sheet |
| `error` | The file could not be downloaded or opened, see `error`; not charged |

The status message of the run counts them: "OCR done: 8 image(s)/page(s) from 8 file(s), 1 without text but not blank,
3 with low confidence, 1 blank, failed 0."

Faded lines beside clear text are looked for and read separately with their own contrast.
A photo of a receipt or a page on a table that reads badly is read again: the sheet of paper is found, cut out and
straightened. Places of words (`bbox`) are always those of the original photo.

When a page has a table, the item also has `tables` (each table as rows of cells, header first) and `markdown` (the
page text with the table as a Markdown table); in `text` the table comes one row per line, cells separated by a tab.
`languagesUsed` appears when the page was read with your languages in a different order (its own language first).

With `searchablePdf` every item has `pdfUrl` - one PDF for the whole source file (all its pages that were read). Pages of a
PDF stay as they are and only get an invisible text layer; images become pages, a JPEG goes in without recompression.
Pages turned by `autoRotate` are upright in the PDF, and pages that already have text are left alone;
with `replaceTextLayer` an old invisible layer is replaced, visible text never is
(such a file usually gets bigger). The PDF is stored
with the run: download it before the run storage expires (7 days on the free Apify plan).

`bbox` is `[x, y, width, height]` in pixels. A file that cannot be downloaded or opened gets an `error` field instead
and is **not charged**.

## Check in CI

Every run saves a record `REPORT` in its key-value store, so a script does not have to look through the pages:

```json
{
  "passed": false, "pages": 6, "ok": 5, "blank": 0, "lowConfidence": 0, "unread": 1, "failedFiles": 0,
  "minConfidence": 80, "problemCount": 1,
  "problems": [{ "url": "https://example.com/scan.pdf", "page": 4, "status": "unread", "confidence": null, "characters": 0 }]
}
```

- Problems are unread pages, pages with low confidence, files with an error, parts that were not processed (a limit of
  charge or of pages) and wrong words. A blank sheet is not a problem.
- Pages may also have `unreadAreas`: places with lines of text (blurred, washed out) that could not be read or were read with doubt, as `[x, y, width, height]`. In
  the report this is the problem `unread_area`, so a lost paragraph beside clear text is seen too.
- Rows of dots in contents and forms are not read as words, pale titles are read together with their page numbers.
- Numbers from pale lines or beside rows of dots that may be read wrong stand in `doubtfulNumbers` and in a warning (`check these numbers from pale lines or beside rows of dots: 40784,42`),
  in the report this is the problem `check_numbers`. The rest of the text stays as it was read.
- `expectedWords`: `["Total", {"word": "Invoice", "count": 2, "page": 1, "file": "scan.pdf"}]`. With `count` the number must be
  exact, so words read twice are noticed too; `page` and `file` (a part of the URL or of the name) are optional.
  When the exact number may vary, give a range: `{"word": "Total", "min": 3, "max": 5}`, or only one of the two.
- `absentWords`: `["Refund"]` - a control that nothing is read where it is not written.
- With `failOnProblems` the run itself ends as FAILED, and CI, n8n or Make stop without extra code. The results are saved
  before that and are charged as usual.

## Receipt and invoice fields

With `extractFields` every page gets `fields` (`null` when the page does not look like a receipt or an invoice):

```json
"fields": {
  "documentType": "receipt",
  "seller": "ТОВ \"ПРИКЛАД МАРКЕТ\"",
  "sellerTaxId": "123456789012",
  "number": "1845021",
  "date": "2026-12-28",
  "dateText": "28.12.2026",
  "time": "14:35",
  "tax": 14.57,
  "total": 87.4,
  "totalConfirmed": true
}
```

- `documentType` is `receipt`, `invoice` or `refund` (also a credit note); the sums of a refund are negative.
- A field that was not found is absent; `dateText` is the date as printed, `date` is always `YYYY-MM-DD`.
- `totalConfirmed: false` means that no other number of the page agrees with the total: check it by eye. The reason is
  also in `warnings`.
- `iban` is returned only when its check digits are right.
- The QR code of a document is read too and helps when the print is bad. When a confirmed print and the QR code differ
  (two receipts in one picture), the print is taken and the total is not confirmed. Known codes: fiscal receipts of Ukraine, payment codes of
  the National Bank of Ukraine and SEPA, Swiss QR-bill, Czech SPAYD.
- The names of the sums are recognized in English, Ukrainian, German, French, Spanish, Italian, Polish, Czech, Dutch,
  Russian and Indonesian. Set `languages` to the language of the document.
- **How exact it is.** Measured in December 2026 on 120 photos and scans of shop receipts from the public SROIE set that
  were not used for tuning: the total was right on 98, the date on 98, the seller on 103. The total was marked as
  confirmed on 90 of them: 85 were exact, 88 within 2 cents. Clean invoices read better, crumpled and faded receipts
  worse: on 66 low-quality phone photos of the CORD set the total was found on 35 and right on 28, and all 7 that were
  marked as confirmed were right. Keep a check by eye for totals that are not confirmed.

## QR codes on crumpled paper

Usual QR decoders expect a flat code. A receipt from a pocket is bent, folded and lit from one side, so the decoder of
this Actor was written for such paper. The error correction of the QR code itself refuses a wrong reading.

Measured in December 2026 on our set of 200 generated photos of receipts (40 for every level: waves, folds, shadows,
perspective, noise), next to four common open-source decoders. On other pictures the numbers differ, the order does not:
on a second set with sharper folds the Actor read 104 of 150 crumpled codes, a common decoder 69. Codes read on our set:

| Paper | This Actor | The best of the four |
|---|---|---|
| Flat | 40 of 40 | 40 of 40 |
| Slightly bent | 40 of 40 | 39 of 40 |
| Crumpled | **38 of 40** | 9 of 40 |
| Very crumpled | **19 of 40** | 1 of 40 |
| Barely readable | **8 of 40** | 0 of 40 |

The Actor read no code wrongly. A code with one torn or faded corner is often read
too: 31 of 50, where common decoders read none.

## Pricing

| Event | Price | What counts |
|---|---|---|
| `image` | **$4.50 per 1,000** ($5 on the free plan, $4.20 on Silver, $4 on Gold and higher) | one OCR'd image, TIFF frame or PDF page |

Plus a start fee of $0.001 per run ($0.0005 per GB of run memory, 2 GB by default), so that a run without results covers its platform cost. The run stops before it would exceed your maximum charge per run.

## Ready-made examples

Each one opens with its input filled in. Put links to your own images there and start it.

- [Image to text (OCR)](https://apify.com/ai_admin/image-to-text-ocr/examples/ocr-image-to-text)
- [OCR Ukrainian images and scans](https://apify.com/ai_admin/image-to-text-ocr/examples/ocr-ukrainian-images)
- [OCR Russian images to text](https://apify.com/ai_admin/image-to-text-ocr/examples/ocr-russian-images)
- [Scanned PDF to text (OCR)](https://apify.com/ai_admin/image-to-text-ocr/examples/scanned-pdf-to-text-ocr)
- [OCR with word bounding boxes](https://apify.com/ai_admin/image-to-text-ocr/examples/ocr-words-bounding-boxes)
- [OCR receipts and screenshots](https://apify.com/ai_admin/image-to-text-ocr/examples/ocr-receipts-screenshots)
- [Bulk OCR for many images](https://apify.com/ai_admin/image-to-text-ocr/examples/bulk-ocr-images)
- [Extract a table from an image (OCR)](https://apify.com/ai_admin/image-to-text-ocr/examples/extract-table-from-image)
- [Invoice table OCR - items, quantities, prices](https://apify.com/ai_admin/image-to-text-ocr/examples/invoice-table-ocr)
- [OCR Cyrillic - Ukrainian and Russian together](https://apify.com/ai_admin/image-to-text-ocr/examples/ocr-cyrillic-ukrainian-russian)

## Guides

- [Read a crumpled receipt with Python - the QR code, date and total that usual scanners miss](https://andriyvk.github.io/crumpled-receipt-qr-code-ocr-python/)
- [Make a scanned PDF searchable with Python - OCR, sideways pages and Ctrl+F](https://andriyvk.github.io/scanned-pdf-to-searchable-pdf-python/)
- [From a scanned price list to a spreadsheet - example with Document to Markdown](https://andriyvk.github.io/scanned-price-list-to-csv/)
  ([українською](https://andriyvk.github.io/uk/skan-prais-lysta-v-tablytsiu/))
- [Ukrainian and Russian text from images - 5 Apify OCR Actors compared, only one read the invoice table](https://andriyvk.github.io/ocr-cyrillic-images-5-actors-compared/)
- [MCP server for document and media tools - OCR, PDF and audio tools for Claude or Cursor](https://andriyvk.github.io/mcp-document-tools-for-ai-agents/)

## Related Actors

- [Document to Markdown for AI](https://apify.com/ai_admin/document-to-markdown) - PDFs, scans and Office files → Markdown, tables, RAG chunks
- [PDF to Image & Image Converter](https://apify.com/ai_admin/pdf-image-converter) - PDF ↔ PNG/JPG/WebP, HEIC → JPG
- [Office to PDF & PDF/A](https://apify.com/ai_admin/office-to-pdf) - Word, Excel, PowerPoint, HTML → PDF/PDF-A
- [Audio & Video Transcriber](https://apify.com/ai_admin/audio-transcriber) - speech to text, SRT and VTT subtitles

Open source: [github.com/AndriyVK/-apify-document-tools](https://github.com/AndriyVK/-apify-document-tools)

## Use with AI agents and code

- **MCP (Claude, Cursor, VS Code, any MCP client):** add `https://mcp.apify.com?tools=ai_admin/image-to-text-ocr` as an MCP server -
  the agent gets one tool with this Actor's input schema and pays per use through your Apify account.
- **One HTTP call that returns the results:**

```bash
curl -X POST "https://api.apify.com/v2/acts/ai_admin~image-to-text-ocr/run-sync-get-dataset-items?token=$APIFY_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"sources": [{"url": "https://api.apify.com/v2/key-value-stores/FloomuI2DrQCJazY8/records/image-en.png"}], "languages": ["eng"], "includeLines": true}'
```
- **Agentic payments:** the Actor is enabled for Apify's agentic payments (x402), so autonomous agents can pay per run.

## Limits

- Pages on yellowed or coloured paper and pale copies are read once more with higher contrast when the first reading gives
  almost nothing.
- Numbers in scanned tables are read twice. Where the two readings differ, both are in `warnings` (`Qty 72 or 12`); a
  table with fewer rows than lines of text is reported too. A misread letter in a name gives no warning.
- Article codes in scanned tables: many letters look the same in Latin and Cyrillic (`BK-101`), so a code takes the alphabet
  of its column. If you know the alphabet, set `codeAlphabet`. Doubtful codes are listed in `warnings`: first those that are
  probably wrong, then those with characters that look alike, or the whole column when it is most of them. This check needs
  a Latin and a Cyrillic language together and does not catch every misread letter: compare codes that matter with the scan.
- Handwriting is recognised poorly; printed text works best. Photos should be in focus, at least ~20 px letter height.
- Tables without rules are found when they have at least 3 rows and 3 columns with clear gaps between columns.
- Password-protected PDFs are not supported. Maximum download size is 200 MB per file.
- For PDFs with a text layer (not scans) use Document to Markdown - it is faster and exact.

## About the author

I am a developer from Ukraine and I build these Actors myself. [LadomSoft](https://ladomsoft.com.ua/) (ladomsoft.com.ua) is my own online
app store, and this Actor has a page there: [Image to Text OCR: Extract Text & Tables from Images & Scans](https://ladomsoft.com.ua/product/apify-image-to-text-ocr/) (in Ukrainian).
