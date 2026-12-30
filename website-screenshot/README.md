# Website Screenshot & URL/HTML to PDF: Full Page, Mobile, Bulk

Capture any web page as an image or a PDF - the whole page or just the first screen, on desktop or a phone - in bulk,
with a download link for each file.

- **Screenshots:** PNG, JPEG or WebP; full page (up to 20,000 px) or viewport; a single element by CSS selector.
- **PDF:** save web pages or your own **raw HTML** (invoices, reports, templates) as PDF - A4, Letter, Legal, A3, A5,
  portrait or landscape, print or screen styles.
- **Devices:** desktop 1920×1080, laptop 1366×768, iPad Pro 11, iPhone 15 Pro, Galaxy S24 (real pixel density), or a
  custom viewport; **dark mode**.
- **Clean captures:** floating cookie and consent banners are hidden, lazy-loaded images are loaded by scrolling, and
  you can inject your own CSS (e.g. hide chat widgets).
- **Safe:** requests to private network addresses are blocked.

## Why this Actor

| | This Actor | Typical alternatives |
|---|---|---|
| **Sheets you can hand over** | 39 real pages saved as PDF: none with cut lines of code, none with a pop-up or bar over every sheet | Plain browser printing of the same pages: 7 with cut code, 9 with something over every sheet (December 2026) |
| **Devices** | Desktop, laptop, iPad, iPhone and Android at real pixel density, dark mode | Often desktop only |
| **PDF** | Web pages **and your own raw HTML** (invoices, reports) to PDF - A4/Letter, margins, print or screen styles | Often screenshot only, or a separate PDF tool |
| **Clean captures** | Cookie banners hidden, lazy images loaded, custom CSS, element screenshots | Banners and empty placeholders in the shot |

**Price: from $4 per 1,000 captures** ($4.50 on Bronze, $5 on the free plan), plus a small start fee per run (see [Pricing](#pricing)). A PDF counts as one capture with any number of sheets, the merged
PDF is free, and a page that does not load is not charged. Links that come from your users are safe to pass on: requests to private
networks are blocked.

## Input

```json
{
  "urls": [{ "url": "https://apify.com" }, { "url": "example.com" }],
  "format": "png",
  "device": "mobile",
  "fullPage": true,
  "hideCookieBanners": true,
  "waitUntil": "load",
  "delayMs": 0
}
```

HTML to PDF:

```json
{
  "html": "<h1>Invoice #42</h1><p>Total: €120</p>",
  "format": "pdf",
  "pdfFormat": "A4",
  "pdfMargin": "15mm"
}
```

| Field | Meaning |
|---|---|
| `urls` | Pages to capture (`https://` is added when missing) |
| `html` | Raw HTML to render (optional) |
| `format` | `png`, `jpeg`, `webp` or `pdf` |
| `device` | `desktop`, `laptop`, `tablet`, `mobile`, `android` |
| `fullPage` | Whole page or just the first screen |
| `selector` | Capture one element, e.g. `#pricing` |
| `hideCookieBanners`, `scrollToBottom`, `css` | Clean-up before capturing |
| `waitUntil`, `delayMs`, `timeoutSecs` | When to capture |
| `viewportWidth`, `viewportHeight`, `darkMode`, `quality` | Look of the capture |
| `pdfFormat`, `pdfLandscape`, `pdfScreenMedia`, `pdfMargin` | PDF options |
| `pdfPageNumbers` | `2 / 7` at the bottom of every sheet, off by default |
| `mergePdf` | Also return `merged.pdf`: all pages in one file, a bookmark for each (free), off by default |

## Output

```json
{
  "url": "https://apify.com",
  "finalUrl": "https://apify.com/",
  "status": 200,
  "title": "Apify: Full-stack web scraping and data extraction platform",
  "format": "png",
  "device": "mobile",
  "key": "0001-apify.com.png",
  "fileUrl": "https://api.apify.com/v2/key-value-stores/.../records/0001-apify.com.png",
  "width": 1179,
  "height": 14820,
  "bannersHidden": 1,
  "blockedRequests": 0
}
```

Pages that answer with an HTTP error (e.g. 404) are captured as they look, with `status` showing the code. When a block page ("Just a
moment...") or an empty page was saved instead of the content, `warnings` says so. A page that
does not load at all gets an `error` field instead and is **not charged**.

### Web page to PDF

- The whole page is printed, also when the site locks it to the height of the window and scrolls inside.
- Chats, pop-ups and other floating blocks do not cover the text on every sheet; a bar at the top stays once. Turn it off with
  `hideCookieBanners: false`. Your own `html` is printed exactly as it is written.
- Long lines of code are wrapped instead of cut, empty sheets at the end are dropped.

## Pricing

| Event | Price | What counts |
|---|---|---|
| `screenshot` | **$4.50 per 1,000** ($5 on the free plan, $4.20 on Silver, $4 on Gold and higher) | one screenshot or PDF |

Plus a start fee of $0.005 per run ($0.0025 per GB of run memory, 2 GB by default), so that a run without results covers its platform cost. The run stops before it would exceed your maximum charge per run.

## Ready-made examples

Each one opens with its input filled in. Put your own pages there and start it.

- [Full-page website screenshot (PNG)](https://apify.com/ai_admin/website-screenshot/examples/full-page-website-screenshot)
- [Mobile website screenshot](https://apify.com/ai_admin/website-screenshot/examples/mobile-website-screenshot)
- [Convert URL to PDF](https://apify.com/ai_admin/website-screenshot/examples/url-to-pdf)
- [Convert HTML code to PDF (Chrome rendering)](https://apify.com/ai_admin/website-screenshot/examples/html-code-to-pdf-chrome)
- [Convert HTML to image (PNG)](https://apify.com/ai_admin/website-screenshot/examples/html-to-image)
- [Bulk website screenshots](https://apify.com/ai_admin/website-screenshot/examples/bulk-website-screenshots)
- [Screenshot of a page element (CSS selector)](https://apify.com/ai_admin/website-screenshot/examples/element-screenshot-css-selector)
- [Dark mode website screenshot](https://apify.com/ai_admin/website-screenshot/examples/dark-mode-website-screenshot)
- [Website thumbnail (JPEG)](https://apify.com/ai_admin/website-screenshot/examples/website-thumbnail-jpeg)
- [Tablet website screenshot](https://apify.com/ai_admin/website-screenshot/examples/tablet-website-screenshot)

## Guides

- [Webpage to PDF in Python: a list of URLs into clean PDFs and one file with bookmarks](https://andriyvk.github.io/webpage-to-pdf-python/)
- [Page screenshots and price tags of a shop - PDF and PNG through the API](https://andriyvk.github.io/uk/znimky-storinok-tsinnyky-pdf-mahazynu/) (in Ukrainian)

## Related Actors

- [Office to PDF & PDF/A](https://apify.com/ai_admin/office-to-pdf) - Word, Excel, PowerPoint, HTML files → PDF/PDF-A
- [Document to Markdown for AI](https://apify.com/ai_admin/document-to-markdown) - PDFs, scans and Office files → Markdown
- [Image to Text OCR](https://apify.com/ai_admin/image-to-text-ocr) - read the text in screenshots

Open source: [github.com/AndriyVK/-apify-document-tools](https://github.com/AndriyVK/-apify-document-tools)

## Use with AI agents and code

- **MCP (Claude, Cursor, VS Code, any MCP client):** add `https://mcp.apify.com?tools=ai_admin/website-screenshot` as an MCP server -
  the agent gets one tool with this Actor's input schema and pays per use through your Apify account.
- **One HTTP call that returns the results:**

```bash
curl -X POST "https://api.apify.com/v2/acts/ai_admin~website-screenshot/run-sync-get-dataset-items?token=$APIFY_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"urls": [{"url": "https://apify.com"}], "format": "png", "device": "desktop", "fullPage": true}'
```

## Limits

- Pages behind a login, CAPTCHA or strong bot protection are captured as the visitor sees them (e.g. a login form).
- A full-page screenshot goes down to 20,000 px. Save a longer page as PDF: it is printed to its end.
- For a page with dozens of huge photos raise `timeoutSecs`: printing them takes longer.

## About the author

I am a developer from Ukraine and I build these Actors myself. [LadomSoft](https://ladomsoft.com.ua/) (ladomsoft.com.ua) is my own online
app store, and this Actor has a page there: [Website Screenshot & URL/HTML to PDF: Full Page, Mobile, API](https://ladomsoft.com.ua/product/apify-website-screenshot/) (in Ukrainian).
