# Video Frame Extractor: TikTok, Facebook, Google Drive & MP4 to Images, Scenes, Keyframes

Turn videos into still images: thumbnails for a gallery, one frame per scene for AI vision or video search, or frames at
the exact moments you need - each with its timecode and a download link.

- **Paste the link you have:** TikTok and Facebook videos, Google Drive and Dropbox share links, or a direct file URL.
- **Five modes:** N evenly spaced frames, one frame every N seconds, exact timestamps (`90.5`, `01:30`, `1:02:03`),
  every **scene change** (adjustable sensitivity), or the video's **keyframes**.
- **JPG, PNG or WebP**, optional downscaling (`maxWidth`).
- **Contact sheet** with all frames and timecodes in one image - free.
- **Video metadata:** duration, resolution, frame rate, codec.
- Files up to 2 GB: MP4, MOV, WebM, MKV, AVI, M4V, MPEG, 3GP and anything else ffmpeg reads.

## Why this Actor

| | This Actor | Typical alternatives in the Apify Store (Oct 2026) |
|---|---|---|
| **Price** | **$2 per 1,000 frames** ($1.50 on Gold+), no per-video fee | $2 per 1,000 frames, often plus $2-10 per 1,000 videos |
| **Links** | TikTok, Facebook, Google Drive, Dropbox, GitHub, any file URL - at the same price | Some charge $5 per 1,000 TikTok videos on top of the frames |
| **Modes** | Evenly spaced, every N seconds, exact timestamps, scene changes, keyframes | Two or three modes |
| **Extras** | Free contact sheet, timecodes, video metadata, JPG/PNG/WebP, downscaling, time window, blank-frame skipping (not charged) | Contact sheet as a paid add-on or missing |

## Input

```json
{
  "sources": [{ "url": "https://example.com/lecture.mp4" }],
  "mode": "scenes",
  "sceneThreshold": 0.3,
  "maxFramesPerVideo": 100,
  "format": "jpg",
  "maxWidth": 1280,
  "contactSheet": true
}
```

| Field | Meaning |
|---|---|
| `sources` | TikTok or Facebook video links, share links from Google Drive, Dropbox or GitHub (access "Anyone with the link"), or direct links to video files. YouTube and Instagram pages are not supported. Files in your own Apify key-value store work too: set the store's access to "Anyone with ID can read" and use `https://api.apify.com/v2/key-value-stores/<store ID>/records/<key>` (the Actor runs with limited permissions and does not use your token). |
| `mode` | `count`, `interval`, `timestamps`, `scenes` or `keyframes` |
| `frameCount` | Frames for `count` |
| `intervalSeconds` | Seconds between frames for `interval` (0.5 = two per second) |
| `timestamps` | Times for `timestamps` |
| `sceneThreshold` | 0.1 = sensitive … 0.5 = hard cuts only |
| `maxFramesPerVideo` | Upper limit for every mode |
| `startTime`, `endTime` | Work only on this part of the video (seconds like `90.5` or `hh:mm:ss`); every mode respects it, and scene analysis is charged only for that part |
| `skipBlankFrames` | Drop black, white and flat-colour frames (fades, title cards); the Actor looks 0.7 s and 2 s later for a real picture (in scenes mode too, so a fade-in still gives its first scene). Skipped frames are not charged |
| `format`, `maxWidth` | Image format and optional downscaling |
| `contactSheet` | One overview image per video (free) |

## Output

One item per video:

```json
{
  "url": "https://example.com/lecture.mp4",
  "fileName": "lecture.mp4",
  "mode": "scenes",
  "duration": 1843.2,
  "width": 1920,
  "height": 1080,
  "fps": 25.0,
  "codec": "h264",
  "frameCount": 42,
  "frames": [
    { "index": 1, "time": 12.48, "timecode": "00:00:12.480", "key": "0001-lecture-00001.jpg",
      "url": "https://api.apify.com/v2/key-value-stores/.../records/0001-lecture-00001.jpg", "bytes": 98211 }
  ],
  "contactSheetUrl": "https://api.apify.com/v2/key-value-stores/.../records/0001-lecture-contact-sheet.jpg"
}
```

In `scenes` mode each item also has `sceneCount` and a `scenes` list - the scene boundaries from the cuts themselves,
at no extra cost:

```json
"sceneCount": 5,
"scenes": [
  { "index": 1, "start": 0, "end": 16.5, "duration": 16.5, "frameIndex": 1, "frameTime": 2 },
  { "index": 2, "start": 16.5, "end": 17.5, "duration": 1.0, "frameIndex": 2, "frameTime": 16.5 }
]
```

`frameTime` can be later than `start` when `skipBlankFrames` replaced a black frame at the cut; it is `null` when the
scene had only blank frames. Each frame also gets `scene` - the number of its scene. If `maxFramesPerVideo` stopped
the search, `scenesTruncated` is `true` and the last scene has no `end`.

A video that cannot be downloaded or decoded gets an `error` field instead and is **not charged**.

## Pricing

| Event | Price | What counts |
|---|---|---|
| `frame` | **$2 per 1,000** ($2.50 on the free plan, $1.50 on Gold and higher) | one extracted frame |
| `scene-minute` | **$1 per 1,000** | only in `scenes` mode: one started minute of video analysed for scene changes |

Plus Apify's standard start fee of $0.05 per 1,000 runs. The contact sheet is free. The run stops before it would exceed
your maximum charge per run.

## Guides

- [Frames from a TikTok link for AI analysis - one API call, scene by scene](https://andriyvk.github.io/tiktok-video-frames-for-ai/)
  ([українською](https://andriyvk.github.io/uk/kadry-z-tiktok-dlia-shi/))
- [Video frames for thumbnails, AI vision and n8n - 4 Apify tools compared on the same video](https://andriyvk.github.io/video-frames-thumbnails-ai-n8n-compared/)
  ([українською](https://andriyvk.github.io/uk/kadry-z-video-praktyka-porivniannia/))
- [Extract frames from video by API - scene detection, blank frame skipping and a free contact sheet](https://andriyvk.github.io/extract-frames-from-video-api/)
  ([українською](https://andriyvk.github.io/uk/kadry-z-video-api/))

## Related Actors

- [Image to Text OCR](https://apify.com/ai_admin/image-to-text-ocr) - read the text on the extracted frames
- [Audio & Video Transcriber](https://apify.com/ai_admin/audio-transcriber) - speech to text, SRT and VTT subtitles
- [PDF to Image & Image Converter](https://apify.com/ai_admin/pdf-image-converter) - PDF ↔ PNG/JPG/WebP, HEIC → JPG

Open source: [github.com/AndriyVK/-apify-document-tools](https://github.com/AndriyVK/-apify-document-tools)

## Use with AI agents and code

- **MCP (Claude, Cursor, VS Code, any MCP client):** add `https://mcp.apify.com?tools=ai_admin/video-frame-extractor` as an MCP server -
  the agent gets one tool with this Actor's input schema and pays per use through your Apify account.
- **One HTTP call that returns the results:**

```bash
curl -X POST "https://api.apify.com/v2/acts/ai_admin~video-frame-extractor/run-sync-get-dataset-items?token=$APIFY_TOKEN" \
  -H "Content-Type: application/json" \
  -d '{"sources": [{"url": "https://api.apify.com/v2/key-value-stores/FloomuI2DrQCJazY8/records/video-en.mp4"}], "mode": "count", "frameCount": 6, "format": "jpg"}'
```

## Limits

- YouTube, Instagram and X page links are not supported. Maximum 2 GB per file, 500 MB per TikTok or Facebook video.
- Scene detection compares brightness and colour between frames: slow fades may produce no frame; lower the sensitivity.
- Videos without hard cuts (interviews, lectures, screen recordings) give only the first scene; the result then has a
  `note` with advice: lower `sceneThreshold` (e.g. 0.1) or use mode `interval`.

## About the author

I am a developer from Ukraine and I build these Actors myself. [LadomSoft](https://ladomsoft.com.ua/) (ladomsoft.com.ua) is my own online
app store, and this Actor has a page there: [Video Frame Extractor: TikTok & MP4 to Images, Keyframes](https://ladomsoft.com.ua/product/apify-video-frame-extractor/) (in Ukrainian).
