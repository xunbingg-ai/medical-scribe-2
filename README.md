# 病历转录助手 (Medical Scribe)

A mobile web app for doctors to record ward consultation audio, transcribe via Tencent Cloud ASR, and format into structured 9-module medical records using DeepSeek.

## Quick Start

```bash
pip install -r requirements.txt
cp .env.example .env   # fill in your API keys
python -m uvicorn app:app --host 0.0.0.0 --port 8000
```

Open `http://<your-ip>:8000` on your phone (same WiFi), or use [ngrok](https://ngrok.com) for remote access.

See **[USAGE.md](USAGE.md)** for full setup instructions, including HTTPS, ngrok, and troubleshooting.

## How It Works

1. Record ward consultation audio in the mobile browser
2. Audio is transcribed via Tencent Cloud ASR (recording file recognition)
3. DeepSeek formats the transcript into a structured 9-section medical record
4. One-click copy to paste into your hospital system

## Requirements

- Python 3.9+
- Tencent Cloud account (ASR service enabled)
- DeepSeek API key
- A phone with a browser (any modern mobile browser works)
