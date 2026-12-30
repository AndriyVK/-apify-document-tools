# Video Transcript & Translation: YouTube, TikTok, Instagram, Facebook

Paste video links, get the **transcript, timestamped segments, SRT / VTT subtitles and an optional translation** -
for YouTube videos and Shorts, TikTok, Instagram Reels, Facebook videos and Reels, X (Twitter), Vimeo and 1,000+ other
sites.

## What makes it different

1. **Translation into Ukrainian and 20 other languages in the same run.** You get the translated transcript and
   ready-to-use SRT/VTT subtitles for it, not only for the original. Of the transcript Actors we found in the Apify
   Store (October 2026), only one other offers translation, at $0.045 / $0.013 per video. Here it costs from $0.007
   per minute. Languages: English, Ukrainian, Russian, German, French, Spanish, Portuguese, Italian, Polish, Dutch,
   Turkish, Czech, Romanian, Swedish, Arabic, Hindi, Indonesian, Vietnamese, Chinese, Japanese, Korean.
2. **All platforms in one Actor.** One input list takes YouTube videos and Shorts, TikTok, Instagram Reels, Facebook
   videos and Reels, X (Twitter), Vimeo and 1,000+ other sites. Most alternatives cover one platform per Actor.
3. **Works when there are no captions.** Captions are used first: fast, any length, one flat price. Without them
   the speech is recognised with **Whisper large-v3**, so TikToks, Reels and YouTube videos without captions still
   get a transcript. Many YouTube transcript tools return nothing in that case.
4. **Failed videos are free.** Private, deleted, blocked or too-long videos get an `error` field and are not
   charged. You pay only for the transcripts you receive.
5. **No API key of your own.** You don't need an OpenAI or any other account: you pay per video through Apify.

Also included: timestamped segments, SRT and VTT subtitle files with download links, and the video's title, author,
upload date, duration and views next to the text. Speech recognition covers 99 spoken languages, including
Ukrainian. Recognition in Ukrainian is common; what is rare is translation into Ukrainian and the other languages.

## Input

```json
{
  "videoUrls": [
    "https://www.youtube.com/watch?v=MLgYJh6OFbY",
    "https://www.tiktok.com/@nasa/video/7698805564884733198"
  ],
  "translateTo": "es",
  "useCaptions": true,
  "maxDurationMinutes": 60
}
```

| Field | Meaning |
|---|---|
| `videoUrls` | Links to single videos. Profile, playlist and search pages are not supported. |
| `translateTo` | Optional language code (`en`, `es`, `de`, `uk`…) to also translate the transcript and subtitles |
| `language` | Spoken language code, or empty to detect it automatically |
| `vocabulary` | Names and terms said in the videos, to spell them correctly (speech recognition only); Ukrainian city names are built in when `language` is `en`, `uk` or `ru` |
| `useCaptions` | Use the video's captions when available (default). Off: always recognise the speech with Whisper |
| `maxDurationMinutes` | Videos without captions longer than this are skipped (free). Captions work for any length |
| `quality` | `accurate` (Whisper large-v3, default) or `fast` (large-v3-turbo) - same price |
| `crossCheck` | Speech recognition only: recognise the audio again with the other model and list where the two disagree (see below). Doubles the recognition price |
| `subtitles` | Save SRT and VTT files (free) |
| `maxSubtitleChars` | Longest line of the SRT and VTT files, e.g. `42`: longer ones are cut at punctuation or between words, with the time of the words. `0` = as recognised (free) |
| `includeSegments` | Include timestamped segments, not only the full text |
| `minConfidence` | Videos with a lower average confidence of recognition (0-100) get the status `low_confidence`; empty = 50 |
| `expectedWords` / `absentWords` | Words that must, or must not, be in the transcript, see [Check in CI](#check-in-ci) |
| `failOnProblems` | Finish the run as FAILED when the check finds problems, after all results are saved. Off by default |

## Output

```json
{
  "url": "https://www.tiktok.com/@nasa/video/7698805564884733198",
  "platform": "tiktok",
  "status": "ok",
  "confidence": 84.2,
  "title": "…",
  "author": "nasa",
  "uploadDate": "20261020",
  "durationSeconds": 45,
  "language": "en",
  "transcriptSource": "speech-recognition",
  "text": "…",
  "segments": [{ "start": 0.0, "end": 3.2, "text": "…" }],
  "srtUrl": "https://api.apify.com/v2/key-value-stores/.../records/0001-7698805564884733198.srt?signature=...",
  "vttUrl": "https://api.apify.com/v2/key-value-stores/.../records/0001-7698805564884733198.vtt?signature=...",
  "translation": { "language": "es", "text": "…", "segments": [], "srtUrl": "…", "vttUrl": "…" }
}
```

`transcriptSource` is `uploaded-captions`, `automatic-captions` or `speech-recognition`.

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

Wind, music and crowd noise break numbers and short words first, and the two Whisper models break them differently.
With `"crossCheck": true` the same audio is recognised by the second model as well, and the item gets the places where
the two transcripts disagree. A real run on a BBC weather report recorded in a storm:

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

The turbo figures match the Met Office forecast for that day (gusts of 60-70 mph, up to 80), and «throughout the
morning» fits the sentence; turbo in turn misheard «gusts of wind of». Each model was wrong in a different place.
`numbers: true` marks the differences with figures in them, the ones that matter most. Times come from the main
transcript. Where both models agree they can still both be wrong, so this narrows the listening down, it does not
replace it. Videos with captions are not cross-checked.

## Check in CI

Every video has a `status`, and speech recognition also gives `confidence` (0-100, `null` when nothing was recognised, and for captions):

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

You pay per result. On any paid Apify plan you get the lower price.

| Event | Free plan | Paid plans | What counts |
|---|---|---|---|
| `video` | $8 / 1,000 | **$6 / 1,000 videos** | one transcript, from captions (any length) or up to 3 minutes of recognised speech |
| `audio-minute` | $5 / 1,000 | $4 / 1,000 minutes | speech recognition only (TikTok, Instagram, Facebook, X…): each started minute after the first 3 |
| `youtube-audio-minute` | $12 / 1,000 | $10 / 1,000 minutes | YouTube videos **without** captions: each started minute, charged instead of `video` |
| `translated-minute` | $10 / 1,000 | $7 / 1,000 minutes | only with `translateTo`: each started minute of translated video (text and subtitles) |

Examples on a paid plan:
- a YouTube video with captions: $0.006, whatever its length;
- a 1-minute TikTok: $0.006;
- the same TikTok translated into Ukrainian: $0.013;
- a 10-minute YouTube video without captions: $0.10;
- a 1-minute TikTok with `crossCheck`: $0.012 (the recognition events are charged twice).

Each run also carries a start fee of $0.0015 per run ($0.0015 per GB of run memory, 1 GB by default), so that a run without results covers its platform cost. Subtitles are free. If a run reaches your
maximum charge, the remaining videos are skipped.

## Privacy

Audio is sent to [Groq](https://groq.com)'s speech-to-text API (Whisper) only when a video has no captions; transcripts
are sent to Groq's language model API only when you ask for a translation. See
[Groq's privacy policy](https://groq.com/privacy-policy/). Results stay in your own Apify run storage. Transcribe only
videos you are allowed to use.
When Groq is at its limit, the same data may go to [Cloudflare Workers AI](https://developers.cloudflare.com/workers-ai/platform/data-usage/)
instead; Cloudflare states that it does not train AI models on it.

## Ready-made examples

Each one opens with its input filled in. Put your own video links there and start it.

- [YouTube video transcript](https://apify.com/ai_admin/social-video-transcript/examples/youtube-video-transcript)
- [Download YouTube subtitles as SRT and VTT](https://apify.com/ai_admin/social-video-transcript/examples/youtube-subtitles-srt-vtt)
- [Translate a YouTube video into Ukrainian](https://apify.com/ai_admin/social-video-transcript/examples/translate-youtube-video-to-ukrainian)
- [Translate YouTube subtitles into Spanish](https://apify.com/ai_admin/social-video-transcript/examples/translate-youtube-subtitles-spanish)
- [TikTok video transcript](https://apify.com/ai_admin/social-video-transcript/examples/tiktok-video-transcript)
- [Translate a TikTok video into Ukrainian](https://apify.com/ai_admin/social-video-transcript/examples/translate-tiktok-to-ukrainian)
- [Facebook video and Reels transcript](https://apify.com/ai_admin/social-video-transcript/examples/facebook-video-transcript)
- [Translate video subtitles into Russian](https://apify.com/ai_admin/social-video-transcript/examples/translate-video-subtitles-russian)
- [Video transcript text for AI and LLMs](https://apify.com/ai_admin/social-video-transcript/examples/video-transcript-for-ai-llm)
- [Bulk video transcripts: YouTube, TikTok, Facebook](https://apify.com/ai_admin/social-video-transcript/examples/bulk-video-transcripts-multi-platform)

## Guides

- [Translate TikTok, Reels and YouTube videos with Ukrainian subtitles by API](https://andriyvk.github.io/translate-videos-ukrainian-subtitles-api/)
  ([українською](https://andriyvk.github.io/uk/pereklad-video-ukrainskoyu-subtytry/))
- [YouTube subtitles in Ukrainian - transcript and translated SRT by API](https://andriyvk.github.io/youtube-subtitles-in-ukrainian/)
- [MCP server for document and media tools - OCR, PDF and audio tools for Claude or Cursor](https://andriyvk.github.io/mcp-document-tools-for-ai-agents/)

## Related Actors

- [Audio & Video Transcriber](https://apify.com/ai_admin/audio-transcriber) - your own audio and video files to text and subtitles
- [Text to Speech](https://apify.com/ai_admin/text-to-speech) · [Video Frame Extractor](https://apify.com/ai_admin/video-frame-extractor)

## Use with AI agents and code

- **MCP (Claude, Cursor, VS Code, any MCP client):** add `https://mcp.apify.com?tools=ai_admin/social-video-transcript`
  as an MCP server - the agent gets one tool with this Actor's input schema and pays per use through your Apify account.
- **One HTTP call that returns the results:**

```bash
curl -X POST "https://api.apify.com/v2/acts/ai_admin~social-video-transcript/run-sync-get-dataset-items?token=$APIFY_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"videoUrls": ["https://www.tiktok.com/@nasa/video/7698805564884733198"], "translateTo": "es"}'
```

## Limits

- The speech service has an hourly and a daily limit shared by all users. When the chosen Whisper model reaches it, the other
  large-v3 model goes on (`model` names both). If both are at the limit, you get the part that is ready, with the status
  `incomplete`, and pay only for its minutes; a video without captions longer than about an hour may need this. Split it or run the rest later.
- Private videos, videos that need a login and live streams are not supported.
- Instagram often blocks downloads from servers; such Reels get an `error` and are free.
- Speaker labels (diarization) are not included.

## About the author

I am a developer from Ukraine and I build these Actors myself. [LadomSoft](https://ladomsoft.com.ua/) (ladomsoft.com.ua) is my own online
app store, and this Actor has a page there: [Video Transcript & Translation: YouTube, TikTok, Reels to Text](https://ladomsoft.com.ua/product/apify-social-video-transcript/) (in Ukrainian).
