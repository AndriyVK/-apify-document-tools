# Document to Markdown for AI: PDF, OCR, Word, Excel, PowerPoint

Turn any business document into clean Markdown, JSON tables and RAG-ready chunks - one Actor for PDF, scanned PDF,
images, DOCX/DOC, XLSX/XLS, PPTX/PPT, ODT/ODS/ODP, RTF and HTML.

- **Every common format in one place.** Modern and legacy Office files (DOC, XLS, PPT, RTF, OpenDocument) are converted too.
- **Share links work as they are:** Google Drive, Google Docs, Sheets and Slides, Dropbox and GitHub links from the "Copy link" button (access
  "Anyone with the link") - no need to build a direct download URL.
- **OCR only where it is needed.** Pages with a text layer are read directly. Scanned pages and images go through
  Tesseract OCR in 11 languages, including **Ukrainian and Russian** (Cyrillic) as well as English, German, French,
  Spanish, Italian, Portuguese, Polish, Dutch and Czech.
- **Structure kept for LLMs.** Headings (`#`, `##`), lists and tables as Markdown, every table also as JSON rows,
  optional chunks with their nearest heading and page numbers for vector databases.
- **Scientific papers.** Two columns are read one after the other, words broken at line ends are joined, indices stay in
  place, numbered sections become headings, tables with horizontal rules only become Markdown tables.

Spreadsheet cells keep their values exactly: text stays text (`96.50` is not turned into `96.5`), numbers follow the
cell's number format (`1,234.50`).

## Why this Actor

| | This Actor | Typical alternatives in the Apify Store (Oct 2026) |
|---|---|---|
| **Price** | **$2 per 1,000 text pages ($1.50 on Gold+), $4 per 1,000 OCR pages** - you pay per page, OCR only for scanned pages | $3-5 per 1,000 PDFs plus $15-20 per 1,000 OCR pages |
| **Formats** | PDF, scans, images, DOCX/DOC, XLSX/XLS, PPTX/PPT, ODT/ODS/ODP, RTF, HTML - one Actor | Mostly PDF only; Office files need another tool |
| **Structure** | Headings, lists, tables as Markdown **and** JSON rows, RAG chunks with their heading | Often plain text, tables lost |
| **Cyrillic** | Ukrainian and Russian OCR built in | English-first OCR |
| **PDF control** | Page ranges, protected PDFs, header/footer and page-number removal | Some offer these, many do not |

## Input

```json
{
  "sources": [
    { "url": "https://example.com/report.pdf" },
    { "url": "https://example.com/contract.docx" }
  ],
  "ocrMode": "auto",
  "ocrLanguages": ["eng", "ukr"],
  "includeTables": true,
  "chunkSize": 1500
}
```

| Field | Meaning |
|---|---|
| `sources` | Document URLs. Files in your own Apify key-value store work too: set the store's access to "Anyone with ID can read" and use `https://api.apify.com/v2/key-value-stores/<store ID>/records/<key>` (the Actor runs with limited permissions and does not use your token). |
| `ocrMode` | `auto` (scanned pages only), `always`, `never` |
| `ocrLanguages` | Languages expected in scans and images |
| `codeAlphabet` | Alphabet of article codes in scanned tables: `auto`, `latin` or `cyrillic`; set it when you know it |
| `includeTables` | Return tables as JSON rows (header first) |
| `parseNumbers` | Also return the numbers of the tables as values, see [Numbers](#numbers). Off by default |
| `chunkSize` | Characters per RAG chunk, `0` = no chunks. A long table is split between rows and every chunk repeats its header row |
| `maxPagesPerDocument` | Pages beyond the limit are skipped and not charged |
| `pageRange` | PDF pages to convert, e.g. `1-3, 5, 10-` (page 10 to the end); only these pages are charged |
| `password` | Password for protected PDFs (stored encrypted, never logged) |
| `removeHeadersFooters` | Drop running headers, footers and page numbers that repeat on most PDF pages - clean text for RAG |
| `minConfidence` | Scanned pages with a lower confidence (0-100) get the status `low_confidence`; empty = 60 |
| `expectedWords` / `absentWords` | Words that must, or must not, be in the result, see [Check in CI](#check-in-ci) |
| `failOnProblems` | Finish the run as FAILED when the check finds problems, after all results are saved. Off by default |

## Output

One dataset item per document:

```json
{
  "url": "https://example.com/report.pdf",
  "fileName": "report.pdf",
  "format": "pdf",
  "sourcePages": 3,
  "textPages": 2,
  "ocrPages": 1,
  "characters": 5120,
  "metadata": { "title": "Quarterly Supply Report", "author": "..." },
  "markdown": "# Quarterly Supply Report\n\nThe warehouse in Lviv received 1,240 pallets...\n\n| Item | Quantity | Price |\n| --- | --- | --- |\n| Cement | 420 | 96.50 |",
  "tables": [[["Item", "Quantity", "Price"], ["Cement", "420", "96.50"]]],
  "pages": [{ "page": 1, "source": "text", "characters": 2310, "status": "ok" }, { "page": 2, "source": "ocr", "characters": 1650, "confidence": 93.4, "status": "ok" }],
  "chunks": [{ "index": 0, "heading": "Quarterly Supply Report", "text": "...", "page": 1, "pageEnd": 2 }],
  "warnings": [],
  "seconds": 1.4
}
```

For PDFs, every chunk has the pages where it begins and ends (`page`, `pageEnd`), so an answer can point to its source.
`pages` shows how each page was read (`source`: `text`, `ocr` or `blank` for an empty sheet); scanned pages also have `confidence`, 0-100 (`null` when nothing was read), and those below 60 are named in `warnings`; `status` is `ok`, `blank`, `unread` (not blank, but no text came out) or `low_confidence`; a page with a picture but almost no text is named in `warnings`.

A document that cannot be downloaded or read gets an `error` field instead and is **not charged**.
Markdown longer than 4 million characters is stored in full in the run's key-value store (`markdownKey`).

## Numbers

`1,234` is a thousand in one country and one point two in another. With `parseNumbers` every number of a table comes with its text, its
value and what decided:

```json
"numbers": [
  { "table": 0, "row": 1, "column": 2, "text": "1.234,50", "value": 1234.5, "format": "1.234,56", "decidedBy": "cell" },
  { "table": 0, "row": 2, "column": 2, "text": "1.234", "value": 1234, "format": "1.234,56", "decidedBy": "column" },
  { "table": 1, "row": 1, "column": 0, "text": "1,234", "value": null, "ambiguous": true, "candidates": [1234, 1.234] }
]
```

- The heading of a table is left out; in a list without a heading the first price is a number like the others.
- The number itself decides when it can, then other numbers of the column, of the table and of the document (`decidedBy`).
- When they do not agree or say nothing, there is no guess: `value` is `null` and `candidates` has both readings.
- Dates, codes with leading zeros, phones and cells with other text are left out. The text in `markdown` and `tables` is never changed.
- `row` and `column` are counted from 0 as in `tables`; the header row is left out.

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
- A place of a scan with lines of text that could not be read or were read with doubt (blurred, washed out) is the problem `unread_area` and a
  warning. Faded lines beside clear text are read separately with their own contrast.
- Rows of dots in contents and forms are not read as words, pale titles are read together with their page numbers. Price lists
  and contents with dots come out as a table: name, value.
- Numbers from such lines or beside rows of dots that may be read wrong are listed in a warning (`check these numbers from pale lines or beside rows of dots: 40784,42`) and are the
  problem `check_numbers`.
- `expectedWords`: `["Total", {"word": "Invoice", "count": 2, "page": 1, "file": "scan.pdf"}]`. With `count` the number must be
  exact, so words read twice are noticed too; `page` and `file` (a part of the URL or of the name) are optional.
  When the exact number may vary, give a range: `{"word": "Total", "min": 3, "max": 5}`, or only one of the two.
- `absentWords`: `["Refund"]` - a control that nothing is read where it is not written.
- With `failOnProblems` the run itself ends as FAILED, and CI, n8n or Make stop without extra code. The results are saved
  before that and are charged as usual.

## Pricing

Pay per event - you pay only for converted pages:

| Event | Price | What counts |
|---|---|---|
| `page` | **$2 per 1,000** ($2.50 on the free plan, $1.50 on Gold and higher) | a PDF page read from its text layer; for Office, HTML and text files - every 3,000 characters of output (at least 1 per document) |
| `ocr-page` | **$4 per 1,000** | a scanned PDF page or an image frame read with OCR |

Plus a start fee of $0.001 per run ($0.0005 per GB of run memory, 2 GB by default), so that a run without results covers its platform cost. Failed documents and skipped pages are not charged, and pages
with a text layer or blank pages are never charged as OCR. The run stops before it
would exceed your maximum charge per run.

## Use with AI agents and code

- **MCP (Claude, Cursor, VS Code, any MCP client):** add `https://mcp.apify.com?tools=ai_admin/document-to-markdown` as an MCP server -
  the agent gets one tool with this Actor's input schema and pays per use through your Apify account.
- **One HTTP call that returns the results:**

```bash
curl -X POST "https://api.apify.com/v2/acts/ai_admin~document-to-markdown/run-sync-get-dataset-items?token=$APIFY_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"sources": [{"url": "https://api.apify.com/v2/key-value-stores/FloomuI2DrQCJazY8/records/text-en.pdf"}, {"url": "https://api.apify.com/v2/key-value-stores/FloomuI2DrQCJazY8/records/doc-uk.docx"}], "ocrMode": "auto", "ocrLanguages": ["eng", "ukr"], "includeTables": true}'
```
- **Agentic payments:** the Actor is enabled for Apify's agentic payments (x402), so autonomous agents can pay per run.

Open source: [github.com/AndriyVK/-apify-document-tools](https://github.com/AndriyVK/-apify-document-tools)

## Ready-made examples

Each one opens with its input filled in. Put links to your own documents there and start it.

- [Extract tables from PDF to JSON](https://apify.com/ai_admin/document-to-markdown/examples/pdf-tables-to-json)
- [OCR Ukrainian scanned PDFs to text](https://apify.com/ai_admin/document-to-markdown/examples/ocr-ukrainian-scanned-pdf)
- [OCR Russian scanned PDFs to text](https://apify.com/ai_admin/document-to-markdown/examples/ocr-russian-scanned-pdf)
- [Convert scanned PDF to Markdown with OCR](https://apify.com/ai_admin/document-to-markdown/examples/scanned-pdf-to-markdown)
- [Split PDF into RAG chunks for vector databases](https://apify.com/ai_admin/document-to-markdown/examples/pdf-to-rag-chunks)
- [Convert Word DOCX to Markdown](https://apify.com/ai_admin/document-to-markdown/examples/word-docx-to-markdown)
- [Convert Excel XLSX sheets to JSON and Markdown](https://apify.com/ai_admin/document-to-markdown/examples/excel-xlsx-to-json)
- [Extract text from PowerPoint PPTX slides](https://apify.com/ai_admin/document-to-markdown/examples/powerpoint-pptx-to-text)
- [Convert old DOC, XLS, PPT and RTF files to Markdown](https://apify.com/ai_admin/document-to-markdown/examples/legacy-doc-xls-ppt-to-markdown)
- [Extract text from images (PNG, JPG, TIFF) with OCR](https://apify.com/ai_admin/document-to-markdown/examples/image-ocr-to-text)

## Guides

- [Scanned price list to a spreadsheet - rows, prices and article codes through one API call](https://andriyvk.github.io/scanned-price-list-to-csv/)
  ([українською](https://andriyvk.github.io/uk/skan-prais-lysta-v-tablytsiu/))
- [Research PDFs to Markdown for RAG - two columns in reading order, sections and tables](https://andriyvk.github.io/research-pdf-to-markdown-for-rag/)
  ([українською](https://andriyvk.github.io/uk/naukovi-pdf-v-markdown-dlia-rag/))
- [Ukrainian scanned PDFs to Markdown for RAG and LLMs](https://andriyvk.github.io/ukrainian-scans-to-markdown/)
- [Ukrainian scans, invoices, Word and Excel to Markdown - 5 Apify Actors on 7 files](https://andriyvk.github.io/ukrainian-documents-to-markdown-5-actors-compared/)
- [MCP server for document and media tools - OCR, PDF and audio tools for Claude or Cursor](https://andriyvk.github.io/mcp-document-tools-for-ai-agents/)

## Related Actors

- [Image to Text OCR](https://apify.com/ai_admin/image-to-text-ocr) - photos and screenshots to text with line and word positions, tables
- [Office to PDF & PDF/A](https://apify.com/ai_admin/office-to-pdf) - Word, Excel, PowerPoint, HTML → PDF/PDF-A
- [PDF to Image & Image Converter](https://apify.com/ai_admin/pdf-image-converter) - PDF ↔ PNG/JPG/WebP, HEIC → JPG
- [Audio & Video Transcriber](https://apify.com/ai_admin/audio-transcriber) - speech to text, SRT and VTT subtitles

## Limits

- Pages on yellowed or coloured paper and pale copies are read once more with higher contrast when the first reading gives
  almost nothing. A page where something is visible but could not be read is named in `warnings`; a blank sheet is not.
- Numbers in scanned tables are read twice. Where the two readings differ, both are in `warnings` (`Qty 72 or 12`); a
  table with fewer rows than lines of text is reported too. A misread letter in a name gives no warning.
- Article codes in scanned tables: many letters look the same in Latin and Cyrillic (`BK-101`), so a code takes the alphabet
  of its column. If you know the alphabet, set `codeAlphabet`. Doubtful codes are listed in `warnings`: first those that are
  probably wrong, then those with characters that look alike, or the whole column when it is most of them. This check needs
  a Latin and a Cyrillic language together and does not catch every misread letter: compare codes that matter with the scan.
- Tables are detected in PDFs with a text layer, in Office/HTML files and in scans and images: ruled tables (also on
  noisy or slightly rotated scans) and tables without rules that have at least 3 rows and 3 columns with clear gaps.
  Merged cells and multi-line cells in tables without rules are not reconstructed.
- With mixed languages such as `["ukr", "eng"]`, Cyrillic words that OCR read with Latin look-alike letters
  (`Apmatypa`) are put back in Cyrillic (`Арматура`) when the Cyrillic word is in Tesseract's dictionary and the
  Latin one is not an English word.
- RTF files keep no heading styles, so their headings arrive as plain paragraphs.
- Password-protected files are not supported. Maximum download size is 200 MB.

## Feedback

Found a document that converts badly? Open an issue with a link to a sample (or a similar public file) - fixes for real
documents get priority.

## About the author

I am a developer from Ukraine and I build these Actors myself. [LadomSoft](https://ladomsoft.com.ua/) (ladomsoft.com.ua) is my own online
app store, and this Actor has a page there: [Document to Markdown for AI: PDF to Markdown, OCR, Tables, Word](https://ladomsoft.com.ua/product/apify-document-to-markdown/) (in Ukrainian).
