# CLAUDE.md

This file provides guidance to Claude Code (claude.ai/code) when working with code in this repository.

## Project Overview

病历转录助手 — a mobile web app for doctors to record ward consultation audio (7–10+ minutes), transcribe via Tencent Cloud ASR, and format into a structured 9-module medical record using DeepSeek V4 Flash. Single-user with optional password protection and one-click copy.

## Start / Dev

```bash
pip install -r requirements.txt
cp .env.example .env   # then fill in real keys
python -m uvicorn app:app --host 0.0.0.0 --port 8000
```

### Local access (same WiFi)

Generating a self-signed cert for HTTPS is required — Android Chrome blocks `getUserMedia` on HTTP:

```bash
openssl req -x509 -newkey rsa:2048 -keyout key.pem -out cert.pem -days 365 -nodes -subj "//CN=localhost"
python -m uvicorn app:app --host 0.0.0.0 --port 8000 --ssl-keyfile key.pem --ssl-certfile cert.pem
```

Phone visits `https://<host-ip>:8000`, bypass the self-signed cert warning.

### Remote access (via ngrok)

One command to get a public HTTPS URL, no cert setup needed. Free tier is sufficient.

```bash
# Terminal 1: start the server (plain HTTP, ngrok handles HTTPS)
python -m uvicorn app:app --host 0.0.0.0 --port 8000

# Terminal 2: expose via ngrok
ngrok http 8000
```

Use the `https://*.ngrok-free.dev` forwarding URL shown in the ngrok output. Phone can access from any network.

## Architecture

Single-service FastAPI app (`app.py`) that serves both the API and the frontend SPA via `StaticFiles` mount at `/`. The static mount is wired last so API routes (`/api/*`) take priority.

**Data flow:**
```
Phone browser (MediaRecorder → WebM/Opus blob)
    → POST /api/process (multipart)
    → Tencent Cloud ASR (CreateRecTask with base64, poll DescribeTaskStatus)
        → if base64 > 5 MB, upload to COS and submit via URL instead
    → DeepSeek API (OpenAI-compatible, response_format json_object)
    → JSON { success, transcription, record }
    → Frontend renders 9-section cards + copy button
```

**Key design decisions:**
- `/api/process` is `def` (not `async def`) — `transcribe_audio` uses `time.sleep` for ASR polling, so FastAPI runs it in a thread pool to avoid blocking the event loop.
- DeepSeek formatting failure is never fatal — the endpoint returns `record: null` + `format_error` so the raw transcription is always preserved.
- Two ASR paths: base64 direct (fast, ≤5 MB encoded) and COS pre-signed URL (fallback, supports longer recordings).

## Environment Variables

All in `.env` (never committed). Required: `TENCENT_SECRET_ID`, `TENCENT_SECRET_KEY`, `DEEPSEEK_API_KEY`. Optional: `COS_BUCKET` (for >10 min recordings), `ACCESS_PASSWORD` (enables password gate on frontend).

## File Map

| File | Role |
|------|------|
| `app.py` | Entire backend — config, ASR, COS, DeepSeek, 3 API endpoints, static mount |
| `static/index.html` | Entire frontend — HTML, CSS, all JS (recording, upload, display, copy, password gate) |

Two files, no build step, no JS dependencies, no database.

## Coding Style

Follow andrej-karpathy-skills:karpathy-guidelines — simplicity first, surgical changes, no over-engineering. Both files are intentionally single-file to keep the project trivial to deploy and reason about. Do not split them without a concrete need.
