# Image to Text OCR: Tables, Invoices & Scans, 38 Languages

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
- **Scan to searchable PDF:** switch on `searchablePdf` and get every file back as a PDF that looks the same, with the
  recognized text under the page - search it with Ctrl+F, select and copy. No extra charge.
- **Several languages done right:** with Ukrainian and Russian together, each page is read with its own language
  first, so letters like `ы`, `ё`, `і` are not lost.
- **Auto-rotate** for pages scanned sideways or upside down; small images are upscaled automatically.
- **Private:** runs on Tesseract inside the Actor - your images are not sent to any third-party OCR service.

## Why this Actor

| | This Actor | Typical alternatives in the Apify Store (Nov 2026) |
|---|---|---|
| **Price** | **$4 per 1,000 images**, no start fee per image | $4-7 per 1,000 (Google Lens wrappers), some add a fee per image |
| **Output** | Text **plus** every line and word with confidence and bounding box | Often plain text only |
| **Tables** | Ruled and borderless tables as rows of cells and Markdown, numbers as printed (`40 530,00`) | Columns read one after another, rows mixed up |
| **Languages** | 38, several at once - incl. Ukrainian, Arabic, Chinese, Japanese, Hindi | Often English-first |
| **Scans** | Scanned PDFs and multi-page TIFFs page by page, auto-rotate | Often images only |
| **Privacy** | OCR runs inside the Actor - images are not sent to Google or other OCR APIs | Several wrap Google Lens |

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
| `searchablePdf` | Also save every source file as a searchable PDF, link in `pdfUrl` |
| `replaceTextLayer` | For `searchablePdf`: replace the invisible text that a scan already has (old archives often have a bad one) with the new text |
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
  "lines": [{ "text": "Quarterly Supply Report", "confidence": 96.3, "bbox": [63, 59, 766, 55] }],
  "width": 2480,
  "height": 3508
}
```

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

## Pricing

| Event | Price | What counts |
|---|---|---|
| `image` | **$4 per 1,000** | one OCR'd image, TIFF frame or PDF page |

Plus a start fee of $0.001 per run ($0.0005 per GB of run memory, 2 GB by default), so that a run without results covers its platform cost. The run stops before it would exceed your maximum charge per run.

## Guides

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
app store, and this Actor has a page there: [Image to Text OCR: Tables, Invoices & Scans, 38 Languages](https://ladomsoft.com.ua/product/apify-image-to-text-ocr/) (in Ukrainian).
