# Repurpuz YouTube Fetch Service

A FastAPI microservice that fetches YouTube channel previews, recent videos, and transcripts for Repurpuz.

## Features

- **Channel preview** - Resolves YouTube channel URLs and returns recent videos from the channel feed
- **Scraping-first fetch path** - Keeps YouTube page/RSS access outside the Vercel app
- **Proxy-aware requests** - Uses the configured proxy for channel and transcript fetches
- **Plain text transcript output** - Keeps the existing transcript endpoint working for the app
- **Railway-friendly logs** - Writes useful fetch status and error codes to stdout

## Endpoints

| Endpoint | Method | Description |
|----------|--------|-------------|
| `/channel/preview` | POST | Fetch channel metadata and recent videos |
| `/transcript` | POST | Fetch transcript as plain text |
| `/health` | GET | Health check |
| `/` | GET | API info |

## Local Development

```bash
# Create virtual environment
python -m venv venv

# Activate (Windows)
venv\Scripts\activate

# Activate (Mac/Linux)
source venv/bin/activate

# Install dependencies
pip install -r requirements.txt

# Run tests
pytest

# Run server
uvicorn main:app --reload --port 8000
```

## Deploy to Railway

1. Connect this repo to Railway.
2. Railway auto-detects Python and uses `Procfile`.
3. Set `ALLOWED_ORIGINS` for the app domains that can call this service.
4. Set proxy environment variables so channel and transcript fetches do not depend on the Railway IP.

## Environment Variables

| Variable | Description |
|----------|-------------|
| `ALLOWED_ORIGINS` | Comma-separated origins allowed to call the service |
| `PROXY_USERNAME` | Proxy username |
| `PROXY_PASSWORD` | Proxy password |
| `PROXY_HOST` | Proxy host, defaults to `geo.iproyal.com` |
| `PROXY_PORT` | Proxy port, defaults to `12321` |
| `YOUTUBE_FETCH_TIMEOUT_SECONDS` | Upstream request timeout, defaults to `12` |
| `YOUTUBE_FETCH_RETRIES` | Retry count, defaults to `3` |
| `CHANNEL_PREVIEW_CACHE_SECONDS` | In-memory channel preview cache TTL, defaults to `900` |

## Channel Preview Usage

```bash
curl -X POST https://your-railway-url/channel/preview \
  -H "Content-Type: application/json" \
  -d '{"channelUrl": "https://www.youtube.com/@GoogleDevelopers"}'
```

Returns JSON with channel metadata and recent videos:

```json
{
  "ok": true,
  "source": "scrape",
  "channel": {
    "channelId": "UC_x5XG1OV2P6uZZ5FSM9Ttw",
    "title": "Google for Developers",
    "handle": "@GoogleDevelopers",
    "thumbnailUrl": "https://...",
    "url": "https://www.youtube.com/channel/UC_x5XG1OV2P6uZZ5FSM9Ttw"
  },
  "videos": []
}
```

Failures are product-safe and loggable:

```json
{
  "ok": false,
  "code": "channel_page_blocked",
  "message": "YouTube blocked the request."
}
```

## Transcript Usage

```bash
curl -X POST https://your-railway-url/transcript \
  -H "Content-Type: application/json" \
  -d '{"videoId": "dQw4w9WgXcQ"}'
```

Returns plain text transcript:

```txt
[♪♪♪] ♪ We're no strangers to love ♪ ♪ You know the rules and so do I ♪ ...
```
