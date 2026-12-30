# Audio & Video Transcriber: Speech to Text, SRT/VTT Subtitles

Turn audio and video files into text, timestamped segments and ready-to-use **SRT / VTT subtitles** with OpenAI's
Whisper large-v3 model - 99 languages, automatic language detection, files of any length.

- **Any audio or video format.** MP3, WAV, M4A, AAC, OGG, OPUS, FLAC, MP4, MOV, MKV, WebM, AVI… The speech track is
  extracted automatically.
- **Share links work as they are:** Google Drive, Dropbox and GitHub links from the "Copy link" button (access
  "Anyone with the link") - no need to build a direct download URL.
- **Long recordings.** Meetings, lectures, podcasts and interviews are split into 10-minute parts and stitched back
  with continuous timestamps.
- **Strong non-English support.** Whisper large-v3 handles Ukrainian, Polish, German, Spanish, Russian and 90+ more
  languages; a vocabulary hint fixes the spelling of names and terms.
- **Subtitles included.** SRT and WebVTT files with download links, plus segments as JSON.

## Why this Actor

| | This Actor | Typical alternatives in the Apify Store (Oct 2026) |
|---|---|---|
| **Price** | **$6 per 1,000 minutes** (36 cents an hour; $5 on Gold+), timestamps and SRT/VTT included | $6-28 per 1,000 minutes |
| **Model** | Whisper **large-v3** - the most accurate Whisper model - for every file | Often smaller, cheaper models, or large-v3 only in a premium mode |
| **Subtitles** | SRT + VTT + timestamped JSON segments in every run | Often text only, or subtitles as a paid extra |
| **No API key** | Nothing to sign up for; pay per minute through Apify | Some ask for your own key of a speech service |
| **Beyond text** | Translation with subtitles in 21 languages, summary and action items, word timestamps, podcast RSS feeds - in one run | Separate tools or paid add-ons |
| **Long files** | Hours-long recordings are split and stitched with continuous timestamps | Tools that send the file to a Whisper API in one request hit its 25 MB limit |

## Input

```json
{
  "sources": [{ "url": "https://example.com/interview.mp3" }, { "url": "https://example.com/webinar.mp4" }],
  "language": "uk",
  "quality": "accurate",
  "vocabulary": "Lviv, Kyivstar, PrivatBank",
  "subtitles": true
}
```

| Field | Meaning |
|---|---|
| `sources` | URLs of audio or video files. Files in your own Apify key-value store work too: set the store's access to "Anyone with ID can read" and use `https://api.apify.com/v2/key-value-stores/<store ID>/records/<key>` (the Actor runs with limited permissions and does not use your token). |
| `language` | ISO code (`en`, `uk`, `de`…) or empty for automatic detection |
| `quality` | `accurate` (Whisper large-v3, default) or `fast` (large-v3-turbo) - same price |
| `crossCheck` | Recognise the audio again with the other model and list where the two disagree (see below). Each minute is charged twice |
| `vocabulary` | Names and terms to spell correctly; Ukrainian city names (Kyiv, Lviv, Kharkiv…) are built in for `en`, `uk` and `ru`: as a hint when `language` is set, and with automatic detection a part where a name looks misheard is recognised again with the hint |
| `subtitles` | Save SRT and VTT files (free) |
| `maxSubtitleChars` | Longest line of the SRT and VTT files, e.g. `42`: longer ones are cut at punctuation or between words, with the time of the words. `0` = as recognised (free) |
| `podcastFeeds`, `maxEpisodesPerFeed` | Podcast RSS feeds: the newest episodes are transcribed, with podcast and episode titles and dates |
| `wordTimestamps` | Every word with its start and end time - for karaoke captions, search and editing (free) |
| `translateTo` | Translate the transcript and the SRT/VTT subtitles into one of 21 languages (en, uk, ru, de, fr, es, pt, it, pl, nl, tr, cs, ro, sv, ar, hi, id, vi, zh, ja, ko). If the audio is already in that language, nothing is translated or charged (`translation.note` says so) |
| `summarize` | Summary, key points and action items (decisions, tasks, deadlines) for each file (free) |
| `minConfidence` | Files with a lower average confidence of recognition (0-100) get the status `low_confidence`; empty = 50 |
| `expectedWords` / `absentWords` | Words that must, or must not, be in the transcript, see [Check in CI](#check-in-ci) |
| `failOnProblems` | Finish the run as FAILED when the check finds problems, after all results are saved. Off by default |

## Output

```json
{
  "url": "https://example.com/interview.mp3",
  "fileName": "interview.mp3",
  "status": "ok",
  "confidence": 85.1,
  "language": "Ukrainian",
  "durationSeconds": 1834.2,
  "billedMinutes": 31,
  "model": "whisper-large-v3",
  "text": "Добрий день! Сьогодні ми поговоримо про…",
  "segments": [{ "start": 0.0, "end": 4.6, "text": "Добрий день!" }],
  "srtUrl": "https://api.apify.com/v2/key-value-stores/.../records/0001-interview.srt?signature=...",
  "vttUrl": "https://api.apify.com/v2/key-value-stores/.../records/0001-interview.vtt?signature=..."
}
```

With the new options the item also has (values shortened):

```json
{
  "words": [{ "start": 0.0, "end": 0.42, "word": "Добрий" }, { "start": 0.42, "end": 0.9, "word": "день!" }],
  "translation": { "language": "en", "text": "Good afternoon! Today we will talk about...", "segments": [],
                   "srtUrl": "https://api.apify.com/.../0001-interview.en.srt", "vttUrl": "https://api.apify.com/.../0001-interview.en.vtt" },
  "summary": { "summary": "The guests discuss...", "keyPoints": ["..."], "actionItems": ["Send the draft by Friday"] },
  "podcastTitle": "Planet Money", "episodeTitle": "Are wildfires making the future uninsurable?",
  "publishedAt": "2026-11-13T23:49:12+00:00", "feedUrl": "https://feeds.npr.org/510289/podcast.xml"
}
```

A file that cannot be downloaded or has no audio track gets an `error` field instead and is **not charged**.

### Missed speech (`gaps`)

Whisper sometimes skips a sentence or two: the transcript reads smoothly, but a few seconds of speech are not in it,
or are a single word («The» for seven seconds). Every transcript is checked for this, free of charge. Each stretch of
5 seconds or more with no text, or almost none, is measured with ffmpeg; where it holds sound and not silence, it is
recognised again on its own. The item then lists these places:

```json
"gaps": [
  { "start": 18.8, "end": 25.4, "status": "filled", "text": "next shipment of cement and steel rods is planned..." },
  { "start": 61.0, "end": 70.2, "status": "unclear", "text": "" }
]
```

`filled`: the speech was found and is now in `text`, `segments` and the subtitles. `unclear`: there is sound but no
clear speech was found (music, noise, crosstalk), worth listening to. No `gaps` field: nothing was missed.

### Cross-check: where to listen again

Wind, music, a bad phone line or several people talking at once break numbers and short words first, and the two
Whisper models break them differently. With `"crossCheck": true` the same audio is recognised by the second model as
well, and the item gets the places where the two transcripts disagree. A real example, a weather report recorded
outdoors in a storm:

```json
"crossCheck": {
  "model": "whisper-large-v3-turbo",
  "agreement": 0.884,
  "differences": [
    { "start": 0.0, "end": 7.0, "text": "gusts of wind of 17 even 18", "other": "just a room of 70 even 80", "numbers": true },
    { "start": 21.0, "end": 28.0, "text": "with drought in", "other": "throughout", "numbers": false }
  ],
  "text": "…the full transcript of the second model…"
}
```

The forecast for that day was gusts of 60-70 mph, up to 80, so the second model got the figures right, and
«throughout the morning» fits the sentence; in turn it misheard «gusts of wind of». `numbers: true` marks the
differences with figures in them, the ones that matter most in minutes, interviews and calls. Times come from the
main transcript. Where both models agree they can still both be wrong, so this narrows the listening down, it does
not replace it. `billedMinutes` shows the doubled count.

## Check in CI

Every file has a `status`, and speech recognition also gives `confidence` (0-100, `null` when nothing was recognised):

| `status` | Meaning |
|---|---|
| `ok` | The transcript is ready |
| `low_confidence` | `confidence` is below 50 or your `minConfidence`: loud noise, a bad line; listen to the recording |
| `no_speech` | There is sound, but no speech was found: music, wind, knocks |
| `silent` | There is nothing to hear |
| `incomplete` | Only the beginning was transcribed: the maximum charge per run was reached |
| `error` | It could not be processed, see `error` |

A run with any of `minConfidence`, `expectedWords`, `absentWords` or `failOnProblems` also saves a record `REPORT` in its key-value
store:

```json
{
  "passed": false, "files": 3, "ok": 2, "noSpeech": 0, "silent": 0, "lowConfidence": 1, "incomplete": 0, "failedFiles": 0,
  "minConfidence": 50, "problemCount": 1,
  "problems": [{ "url": "https://example.com/call.mp3", "status": "low_confidence", "confidence": 41.3, "characters": 512 }]
}
```

- When a fifth of a recording or more is sound without clear speech (see `gaps`), it is a problem `unclear_parts` and a warning.
- A silent recording is not a problem; every other status except `ok` is, and so are wrong words, files that were not reached
  and a translation or a cross-check that was asked for and not done.
- `expectedWords`: `["invoice", {"word": "contract", "count": 2, "file": "call-1"}]`; `count` must be exact.
  When it may vary, give a range: `{"word": "invoice", "min": 3, "max": 5}`, or only one of the two.
  `absentWords`: `["refund"]` - a control that nothing is added to the speech.
- With `failOnProblems` the run itself ends as FAILED, and CI, n8n or Make stop without extra code. The results are saved
  before that and are charged as usual.
- Speech models tend to write "Thank you" or the name of a subtitle maker over music and silence. Such lines are taken out, and
  the Actor is tested on silence, hum, noise, music and knocks.

## Pricing

| Event | Price | What counts |
|---|---|---|
| `audio-minute` | **$6 per 1,000 minutes** ($7 on the free plan, $5 on Gold and higher) | every started minute of transcribed audio (at least 1 per file); twice with `crossCheck`; one more per minute with `translateTo` (not when the audio is already in that language) |

Plus a start fee of $0.002 per run ($0.001 per GB of run memory, 2 GB by default; before 30 December 2026 it was lower), so that a run without results covers its platform cost. Subtitles, word timestamps and summaries are free. The run transcribes only as many minutes as
fit under your maximum charge per run and marks the item with a warning.

## Privacy

The speech track is sent to [Groq](https://groq.com)'s speech-to-text API, which runs the Whisper model; with
`translateTo` or `summarize` the transcript text also goes to a language model on Groq; see
[Groq's privacy policy](https://groq.com/privacy-policy/). This Actor keeps files only in your own Apify run storage.
When Groq is at its limit, the same data may go to [Cloudflare Workers AI](https://developers.cloudflare.com/workers-ai/platform/data-usage/)
instead; Cloudflare states that it does not train AI models on it.

## Guides

- [Transcribe audio and podcasts by API - word timestamps, translation into 21 languages and a free summary](https://andriyvk.github.io/transcribe-audio-podcasts-api/)
  ([українською](https://andriyvk.github.io/uk/rozshyfrovka-audio-podkastiv-api/))
- [YouTube subtitles in Ukrainian - transcript and translated SRT by API](https://andriyvk.github.io/youtube-subtitles-in-ukrainian/) (the same speech recognition, incl. `crossCheck`)
- [MCP server for document and media tools - OCR, PDF and audio tools for Claude or Cursor](https://andriyvk.github.io/mcp-document-tools-for-ai-agents/)

## Related Actors

- [Video Transcript & Translation](https://apify.com/ai_admin/social-video-transcript) - links instead of files: YouTube, TikTok, Instagram, Facebook, X
- [Text to Speech](https://apify.com/ai_admin/text-to-speech) - the other direction: text to natural speech and subtitles
- [Document to Markdown for AI](https://apify.com/ai_admin/document-to-markdown) - PDFs, scans, Office files → Markdown
- [Office to PDF & PDF/A](https://apify.com/ai_admin/office-to-pdf) · [PDF to Image & Image Converter](https://apify.com/ai_admin/pdf-image-converter)

Open source: [github.com/AndriyVK/-apify-document-tools](https://github.com/AndriyVK/-apify-document-tools)

## Use with AI agents and code

- **MCP (Claude, Cursor, VS Code, any MCP client):** add `https://mcp.apify.com?tools=ai_admin/audio-transcriber` as an MCP server -
  the agent gets one tool with this Actor's input schema and pays per use through your Apify account.
- **One HTTP call that returns the results:**

```bash
curl -X POST "https://api.apify.com/v2/acts/ai_admin~audio-transcriber/run-sync-get-dataset-items?token=$APIFY_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"sources": [{"url": "https://api.apify.com/v2/key-value-stores/FloomuI2DrQCJazY8/records/speech-en.mp3"}], "language": "en"}'
```
- **Agentic payments:** the Actor is enabled for Apify's agentic payments (x402), so autonomous agents can pay per run.

## Limits

- The speech service has an hourly and a daily limit shared by all users. When the chosen Whisper model reaches it, the other
  large-v3 model goes on (`model` names both). If both are at the limit, you get the part that is ready, with the status
  `incomplete`, and pay only for its minutes; a recording longer than about an hour may need this. Split it or run the rest later.
- YouTube and other streaming pages are not supported - provide a direct link to the media file.
- Maximum download size is 200 MB per file.
- Speaker labels (diarization) are not included.

## About the author

I am a developer from Ukraine and I build these Actors myself. [LadomSoft](https://ladomsoft.com.ua/) (ladomsoft.com.ua) is my own online
app store, and this Actor has a page there: [Audio & Video Transcriber: Transcription, Speech to Text, SRT](https://ladomsoft.com.ua/product/apify-audio-transcriber/) (in Ukrainian).
