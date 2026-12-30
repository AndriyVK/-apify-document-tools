# PDF to Image & Image Converter: PNG, JPG, WebP, HEIC, PDF

Render PDF pages to images, turn images into PDF and convert images between formats - including iPhone **HEIC** photos -
in bulk, with a download link for every file.

- **PDF → PNG, JPG, WebP or TIFF.** Choose the DPI (72 for thumbnails, 300 for print) and the pages (`1-3,5,8-`).
- **Images → PDF.** One PDF per image, or all images merged into a single PDF.
- **Image format conversion.** PNG, JPG, WebP, TIFF, GIF, BMP, HEIC/HEIF and AVIF in, PNG/JPG/WebP/TIFF out;
  multi-page TIFFs are split into frames; EXIF rotation is applied; optional downscaling.
- **True colours of iPhone photos.** Photos in Display P3 are converted to sRGB for JPG, WebP and PDF, so they do not come out
  paler; PNG and TIFF keep the colour profile.
- **Private by default.** GPS coordinates and camera data of a photo are not copied.
- **Share links work as they are:** Google Drive, Dropbox and GitHub links from the "Copy link" button (access
  "Anyone with the link") - no need to build a direct download URL.
- **ZIP of everything** and per-file download links in the dataset.

## Why this Actor

| | This Actor | Typical alternatives in the Apify Store (Oct 2026) |
|---|---|---|
| **Both directions** | PDF → images **and** images → PDF in one Actor, plus image format conversion | Often one direction per tool |
| **iPhone HEIC** | HEIC/HEIF → JPG/PNG/WebP/PDF | Rarely supported |
| **Control** | DPI 36-600, page ranges (`1-3,5,8-`), quality, max width, merge, ZIP | Often fixed settings |

**Price: from $2 per 1,000 images or pages** ($2.20 on Bronze, $2.50 on the free plan), with no fee per file, plus a small start fee per run (see [Pricing](#pricing)). Merging and ZIP are free.

## Input

```json
{
  "sources": [{ "url": "https://example.com/catalog.pdf" }, { "url": "https://example.com/IMG_0042.heic" }],
  "outputFormat": "jpg",
  "dpi": 150,
  "pages": "1-3",
  "quality": 85,
  "maxWidth": 1600,
  "zipAll": true
}
```

| Field | Meaning |
|---|---|
| `sources` | URLs of PDFs or images. Files in your own Apify key-value store work too: set the store's access to "Anyone with ID can read" and use `https://api.apify.com/v2/key-value-stores/<store ID>/records/<key>` (the Actor runs with limited permissions and does not use your token). |
| `outputFormat` | `png`, `jpg`, `webp`, `tiff`, or `pdf` (images only) |
| `dpi` | Resolution for PDF pages, 36-600 |
| `pages` | PDF pages to render, empty = all |
| `quality` | JPG/WebP quality 10-100 |
| `maxWidth` | Downscale wider images, 0 = keep size |
| `keepDate` | Copy the date a photo was taken into the converted image, off by default. GPS coordinates are never copied |
| `mergeImagesIntoOnePdf` | With `pdf` output: also return `merged.pdf` (free) |
| `zipAll` | Also return `all-files.zip` (free) |

## Output

```json
{
  "url": "https://example.com/catalog.pdf",
  "fileName": "catalog.pdf",
  "kind": "pdf",
  "outputFormat": "jpeg",
  "sourcePages": 12,
  "count": 3,
  "files": [
    { "key": "0001-catalog-p0001.jpg", "url": "https://api.apify.com/v2/key-value-stores/.../records/0001-catalog-p0001.jpg?signature=...", "bytes": 182311 }
  ],
  "warnings": []
}
```

A file that cannot be downloaded or opened gets an `error` field instead and is **not charged**.

## Pricing

| Event | Price | What counts |
|---|---|---|
| `page` | **$2.20 per 1,000** ($2.50 on the free plan, $2.10 on Silver, $2 on Gold and higher) | one produced image (a rendered PDF page or a converted image frame), or one PDF made from an image |

Plus a start fee of $0.001 per run ($0.0005 per GB of run memory, 2 GB by default), so that a run without results covers its platform cost. Merging and ZIP are free. The run stops before it would exceed
your maximum charge per run.

## Ready-made examples

Each one opens with its input filled in. Put links to your own files there and start it.

- [Convert PDF pages to PNG images](https://apify.com/ai_admin/pdf-image-converter/examples/pdf-to-png)
- [Convert PDF to high-quality JPG (300 DPI)](https://apify.com/ai_admin/pdf-image-converter/examples/pdf-to-jpg-300-dpi)
- [Create PDF page thumbnails](https://apify.com/ai_admin/pdf-image-converter/examples/pdf-thumbnails)
- [Get the first page of a PDF as an image](https://apify.com/ai_admin/pdf-image-converter/examples/pdf-first-page-preview)
- [Convert iPhone HEIC photos to JPG](https://apify.com/ai_admin/pdf-image-converter/examples/heic-to-jpg)
- [Merge images into one PDF](https://apify.com/ai_admin/pdf-image-converter/examples/images-to-one-pdf)
- [Convert PNG and JPG images to WebP](https://apify.com/ai_admin/pdf-image-converter/examples/png-to-webp)
- [Split multi-page TIFF into PNG images](https://apify.com/ai_admin/pdf-image-converter/examples/multi-page-tiff-to-png)
- [Convert PDF pages to WebP](https://apify.com/ai_admin/pdf-image-converter/examples/pdf-to-webp)
- [Resize images in bulk](https://apify.com/ai_admin/pdf-image-converter/examples/resize-images-bulk)

## Guides

- [Convert HEIC photos to JPG in Python in bulk](https://andriyvk.github.io/heic-to-jpg-python-bulk/)
- [PDF catalogue and HEIC photos from an iPhone to JPG in one run](https://andriyvk.github.io/uk/pdf-kataloh-heic-u-foto-dlia-mahazynu/) (in Ukrainian)

## Related Actors

- [Office to PDF & PDF/A](https://apify.com/ai_admin/office-to-pdf) - Word, Excel, PowerPoint, HTML → PDF/PDF-A
- [Document to Markdown for AI](https://apify.com/ai_admin/document-to-markdown) - PDFs, scans and Office files → Markdown, tables, RAG chunks

Open source: [github.com/AndriyVK/-apify-document-tools](https://github.com/AndriyVK/-apify-document-tools)

## Use with AI agents and code

- **MCP (Claude, Cursor, VS Code, any MCP client):** add `https://mcp.apify.com?tools=ai_admin/pdf-image-converter` as an MCP server -
  the agent gets one tool with this Actor's input schema and pays per use through your Apify account.
- **One HTTP call that returns the results:**

```bash
curl -X POST "https://api.apify.com/v2/acts/ai_admin~pdf-image-converter/run-sync-get-dataset-items?token=$APIFY_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"sources": [{"url": "https://api.apify.com/v2/key-value-stores/FloomuI2DrQCJazY8/records/text-3p-en.pdf"}], "outputFormat": "jpg", "dpi": 150, "pages": "1-2"}'
```
- **Agentic payments:** the Actor is enabled for Apify's agentic payments (x402), so autonomous agents can pay per run.

## Limits

- Password-protected PDFs are not supported. Maximum download size is 200 MB per file.
- Very large pages at high DPI produce large images; use `maxWidth` to keep them small.

## About the author

I am a developer from Ukraine and I build these Actors myself. [LadomSoft](https://ladomsoft.com.ua/) (ladomsoft.com.ua) is my own online
app store, and this Actor has a page there: [PDF to Image & Image Converter: PNG, JPG, WebP, HEIC, PDF](https://ladomsoft.com.ua/product/apify-pdf-image-converter/) (in Ukrainian).
