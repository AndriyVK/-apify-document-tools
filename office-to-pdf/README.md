# Office to PDF & PDF/A: Word, Excel, PowerPoint, HTML, Images

Convert office documents to PDF - or to archival **PDF/A-2b** - in bulk, with a download link for every file.
Word, Excel, PowerPoint, OpenDocument, RTF, TXT, CSV, HTML and images, modern and legacy formats alike.

- **All common formats.** DOCX, DOC, ODT, RTF, TXT, HTML, XLSX, XLS, ODS, CSV, PPTX, PPT, ODP, PNG, JPG, TIFF, SVG.
- **Share links work as they are:** Google Drive, Google Docs, Sheets and Slides, Dropbox and GitHub links from the "Copy link" button (access
  "Anyone with the link") - no need to build a direct download URL.
- **PDF/A for archives and e-filing.** One switch produces PDF/A-2b, the format courts, tax portals and archives ask for.
  Comments of reviewers never get into the PDF. Sound and video of a presentation, which PDF/A does not allow, are left out, and `warnings`
  says so.
- **Faithful layout.** LibreOffice with metric-compatible fonts (Calibri, Cambria, Arial, Times New Roman, Courier
  equivalents) keeps line and page breaks; Cyrillic, Greek and most Latin scripts are covered.
- **Aptos and other fonts that are not free.** Aptos (the default font of new Word files), Segoe UI, Trebuchet, Tahoma, Garamond, Book
  Antiqua and others print in the installed font closest to them in width. The choice was checked on 101 real Word files by the page count
  Word itself had saved in them.
- **Arabic script with every mark.** Arabic, Persian, Urdu, Sindhi, Pashto and Quran verses with all their signs keep whole, joined words in
  every input format. Fonts embedded in the document are used first.
- **Tracked changes do not spoil the page.** A Word file with revisions still in it prints as its final text: insertions kept, deletions
  left out. `showChanges` prints them in colour instead, and `warnings` tells you which files had them.
- **Batch and merge.** Convert hundreds of files in one run and optionally get them merged into a single PDF.

## Why this Actor

| | This Actor | Typical alternatives |
|---|---|---|
| **Archival PDF/A-2b** | One switch - for courts, tax portals, e-invoicing and long-term archives | Usually plain PDF only |
| **Legacy files** | DOC, XLS, PPT, RTF and OpenDocument convert as well as DOCX/XLSX/PPTX | Modern formats only, or none at all |
| **Price** | **from $8 per 1,000 documents** ($8.80 on Bronze, $10 on the free plan) for any number of pages, plus a small start fee per run (see [Pricing](#pricing)) | Online converters: subscriptions or per-page fees; many PDF tools in the Store only render web pages |
| **Batch + merge** | Hundreds of files per run, optional single merged PDF, links for every file | Often one file at a time |
| **Privacy** | LibreOffice runs inside the Actor; files are not sent to a third-party conversion API | Many converters upload your files to an external service |

## Input

```json
{
  "sources": [
    { "url": "https://example.com/contract.docx" },
    { "url": "https://example.com/price-list.xlsx" }
  ],
  "pdfA": false,
  "showChanges": false,
  "mergeIntoOne": true
}
```

| Field | Meaning |
|---|---|
| `sources` | File URLs. Files in your own Apify key-value store work too: set the store's access to "Anyone with ID can read" and use `https://api.apify.com/v2/key-value-stores/<store ID>/records/<key>` (the Actor runs with limited permissions and does not use your token). |
| `pdfA` | Produce PDF/A-2b instead of plain PDF |
| `showChanges` | Word and OpenDocument files with tracked changes: off (default) - the PDF shows the final text; on - insertions and deletions are printed in colour |
| `mergeIntoOne` | Also return `merged.pdf` with all converted documents in input order (no extra charge) |

## Output

One dataset item per document:

```json
{
  "url": "https://example.com/contract.docx",
  "fileName": "contract.docx",
  "format": "docx",
  "pdfUrl": "https://api.apify.com/v2/key-value-stores/.../records/0001-contract.pdf?signature=...",
  "pdfKey": "0001-contract.pdf",
  "pages": 4,
  "bytes": 58211,
  "pdfA": false,
  "warnings": []
}
```

`warnings` names what is worth a look in the source file: tracked changes, sound or video left out of PDF/A, own text typed in place of the line above the footnotes (the PDF has a plain line there), or a field linked to a document property when the text saved
on the page and the property differ (both values are given).

The PDFs are stored in the run's key-value store; `pdfUrl` is a ready download link. A document that cannot be
downloaded or opened (damaged, password-protected, wrong extension) gets an `error` field instead and is **not charged**.

## Pricing

Pay per event:

| Event | Price | What counts |
|---|---|---|
| `document` | **$8.80 per 1,000** ($10 on the free plan, $8.40 on Silver, $8 on Gold and higher) | one successfully converted document (any number of pages) |

Plus a start fee of $0.002 per run ($0.001 per GB of run memory, 2 GB by default), so that a run without results covers its platform cost. Merging is free. The run converts only as many documents as fit
under your maximum charge per run.

## Use with AI agents and code

- **MCP (Claude, Cursor, VS Code, any MCP client):** add `https://mcp.apify.com?tools=ai_admin/office-to-pdf` as an MCP server -
  the agent gets one tool with this Actor's input schema and pays per use through your Apify account.
- **One HTTP call that returns the results:**

```bash
curl -X POST "https://api.apify.com/v2/acts/ai_admin~office-to-pdf/run-sync-get-dataset-items?token=$APIFY_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"sources": [{"url": "https://api.apify.com/v2/key-value-stores/FloomuI2DrQCJazY8/records/doc-en.docx"}, {"url": "https://api.apify.com/v2/key-value-stores/FloomuI2DrQCJazY8/records/sheet-en.xlsx"}], "pdfA": true, "mergeIntoOne": false}'
```
- **Agentic payments:** the Actor is enabled for Apify's agentic payments (x402), so autonomous agents can pay per run.

Open source: [github.com/AndriyVK/-apify-document-tools](https://github.com/AndriyVK/-apify-document-tools)

## Ready-made examples

Each one opens with its input filled in. Put links to your own documents there and start it.

- [Convert Word DOCX to PDF in bulk](https://apify.com/ai_admin/office-to-pdf/examples/word-docx-to-pdf)
- [Convert DOCX to PDF/A for archives and e-filing](https://apify.com/ai_admin/office-to-pdf/examples/docx-to-pdf-a-archive)
- [Convert Excel XLSX to PDF](https://apify.com/ai_admin/office-to-pdf/examples/excel-xlsx-to-pdf)
- [Convert PowerPoint PPTX to PDF](https://apify.com/ai_admin/office-to-pdf/examples/powerpoint-pptx-to-pdf)
- [Convert HTML files to PDF](https://apify.com/ai_admin/office-to-pdf/examples/html-to-pdf)
- [Merge Word, Excel and PowerPoint files into one PDF](https://apify.com/ai_admin/office-to-pdf/examples/merge-office-files-into-one-pdf)
- [Convert old Word DOC files to PDF](https://apify.com/ai_admin/office-to-pdf/examples/legacy-doc-to-pdf)
- [Convert OpenDocument ODT, ODS, ODP to PDF](https://apify.com/ai_admin/office-to-pdf/examples/odt-opendocument-to-pdf)
- [Convert images (PNG, JPG, TIFF) to PDF](https://apify.com/ai_admin/office-to-pdf/examples/images-to-pdf)
- [Convert RTF documents to PDF](https://apify.com/ai_admin/office-to-pdf/examples/rtf-to-pdf)

## Guides

- [Convert Word to PDF in Python without Word, checked word by word on 102 files](https://andriyvk.github.io/word-to-pdf-python-without-word/)
- [Word, Excel and PowerPoint to PDF/A by API for archives and e-filing](https://andriyvk.github.io/office-to-pdf-a-archive/)
- [MCP server for document and media tools - OCR, PDF and audio tools for Claude or Cursor](https://andriyvk.github.io/mcp-document-tools-for-ai-agents/)

## Related Actors

- [Document to Markdown for AI](https://apify.com/ai_admin/document-to-markdown) - the other direction: PDFs, scans and Office files → Markdown, tables, RAG chunks
- [PDF to Image & Image Converter](https://apify.com/ai_admin/pdf-image-converter) - PDF pages → PNG/JPG/WebP, images → PDF
- [Website Screenshot & URL/HTML to PDF](https://apify.com/ai_admin/website-screenshot) - web pages → PDF in a real browser

## Limits

- Password-protected files are not supported. Maximum download size is 200 MB per file.
- Fonts that are not installed are replaced by the closest installed ones: the look changes slightly, and a long document may come out a page
  shorter or longer than in Word.
- Multi-page TIFF images may be converted to their first page only.
- Macros are not executed (LibreOffice default macro security).

## About the author

I am a developer from Ukraine and I build these Actors myself. [LadomSoft](https://ladomsoft.com.ua/) (ladomsoft.com.ua) is my own online
app store, and this Actor has a page there: [Office to PDF & PDF/A: Word to PDF, DOCX, Excel, PowerPoint](https://ladomsoft.com.ua/product/apify-office-to-pdf/) (in Ukrainian).
