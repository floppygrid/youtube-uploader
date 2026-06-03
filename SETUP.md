# YouTube Batch Uploader — Setup Guide

## What you get

| File | Purpose |
|------|---------|
| `youtube_uploader.py` | Main upload script |
| `videos.csv` | Edit this to list your videos + metadata |
| `client_secrets.json` | **You create this** — your Google API credentials |

---

## Step 1 — Enable the YouTube Data API

1. Go to [Google Cloud Console](https://console.cloud.google.com/)
2. Create a new project (or select an existing one)
3. Navigate to **APIs & Services → Library**
4. Search for **YouTube Data API v3** and click **Enable**

---

## Step 2 — Create OAuth 2.0 Credentials

1. Go to **APIs & Services → Credentials**
2. Click **+ Create Credentials → OAuth client ID**
3. Set Application type to **Desktop app**, give it a name
4. Click **Create**, then **Download JSON**
5. Rename the downloaded file to `client_secrets.json`
6. Place `client_secrets.json` in the **same folder** as `youtube_uploader.py`

> **First-time only:** The script will open a browser window asking you to sign in
> to your Google account and grant upload permission. This only happens once — 
> your token is saved to `token.json` and auto-refreshed after that.

---

## Step 3 — Install dependencies

```bash
pip install google-auth google-auth-oauthlib google-api-python-client tqdm
```

---

## Step 4 — Prepare your videos.csv

Edit `videos.csv` with your video details. All columns except `file` are optional.

| Column | Required | Description | Example |
|--------|----------|-------------|---------|
| `file` | ✅ | Filename (relative to `--folder`) | `intro.mp4` |
| `title` | | Video title (max 100 chars) | `My First Video` |
| `description` | | Video description (max 5000 chars) | `Subscribe for more!` |
| `tags` | | Comma-separated tags | `python,coding,tutorial` |
| `category` | | Category name or ID (see below) | `Education` |
| `privacy` | | `public`, `private`, or `unlisted` | `public` |
| `schedule_time` | | ISO 8601 UTC datetime for scheduled publish | `2026-06-01T10:00:00Z` |

> **Scheduling note:** When `schedule_time` is set, privacy is automatically forced
> to `private` (YouTube requirement). The video goes public at the scheduled time.

### Category names

`Film & Animation`, `Music`, `Pets & Animals`, `Sports`, `Travel & Events`,
`Gaming`, `People & Blogs`, `Comedy`, `Entertainment`, `News & Politics`,
`Howto & Style`, `Education`, `Science & Technology`, `Nonprofits & Activism`

---

## Step 5 — Run the uploader

```bash
# Test first (no actual uploads):
python youtube_uploader.py --csv videos.csv --folder ./videos --dry-run

# Upload for real:
python youtube_uploader.py --csv videos.csv --folder ./videos
```

Results are saved to `upload_results.csv` with video IDs and URLs.

---

## Troubleshooting

| Problem | Fix |
|---------|-----|
| `client_secrets.json not found` | Download credentials from Google Cloud Console |
| `quota exceeded` | YouTube API has a daily quota (~10,000 units). Each upload costs ~1,600 units. |
| `403 forbidden` | Make sure YouTube Data API v3 is enabled in your project |
| Video stuck as `private` after schedule time | Check the `schedule_time` format — must be ISO 8601 UTC e.g. `2026-06-01T10:00:00Z` |
| Upload fails mid-way | The script retries up to 10 times with exponential back-off |
