#!/usr/bin/env python3
"""
YouTube Batch Video Uploader
-----------------------------
Uploads videos to YouTube from a folder using a CSV file for metadata.
Supports titles, descriptions, tags, categories, privacy settings, and scheduled publishing.

Usage:
    python youtube_uploader.py --csv videos.csv --folder ./videos
    python youtube_uploader.py --csv videos.csv --folder ./videos --profile gaming
    python youtube_uploader.py --list-channels            # show all channels on an account
    python youtube_uploader.py --list-channels --profile gaming

Requirements:
    pip install google-auth google-auth-oauthlib google-api-python-client tqdm
"""

import argparse
import csv
import os
import sys
import time
import json
from datetime import datetime

from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload
from tqdm import tqdm

# ─── CONFIGURATION ────────────────────────────────────────────────────────────

# OAuth2 scopes required
SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]

# Path to your OAuth2 credentials JSON (downloaded from Google Cloud Console)
CLIENT_SECRETS_FILE = "client_secrets.json"

# Token file template — profile name is inserted at runtime e.g. token_default.json
TOKEN_FILE_TEMPLATE = "token_{profile}.json"

# Retry settings for resumable uploads
MAX_RETRIES = 10
RETRIABLE_STATUS_CODES = [500, 502, 503, 504]

# YouTube category IDs (most common)
CATEGORY_IDS = {
    "Film & Animation": "1",
    "Autos & Vehicles": "2",
    "Music": "10",
    "Pets & Animals": "15",
    "Sports": "17",
    "Travel & Events": "19",
    "Gaming": "20",
    "People & Blogs": "22",
    "Comedy": "23",
    "Entertainment": "24",
    "News & Politics": "25",
    "Howto & Style": "26",
    "Education": "27",
    "Science & Technology": "28",
    "Nonprofits & Activism": "29",
}

# ─── AUTHENTICATION ────────────────────────────────────────────────────────────

def authenticate(profile="default"):
    """
    Authenticate via OAuth2 and return an authorized YouTube API client.

    Each profile gets its own token file so you can manage multiple channels
    without re-authenticating every time.

    Args:
        profile: A short name for this channel/account (e.g. "main", "gaming").
                 Tokens are saved as token_<profile>.json

    Returns:
        Authorised YouTube API client
    """
    token_file = TOKEN_FILE_TEMPLATE.format(profile=profile)
    creds = None

    # Load saved token if it exists
    if os.path.exists(token_file):
        creds = Credentials.from_authorized_user_file(token_file, SCOPES)

    # If no valid credentials, prompt the user to log in
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not os.path.exists(CLIENT_SECRETS_FILE):
                print(f"\n❌  '{CLIENT_SECRETS_FILE}' not found.")
                print("    Download it from: https://console.cloud.google.com/apis/credentials")
                print("    Then place it in the same folder as this script.\n")
                sys.exit(1)
            print(f"\n🌐  Opening browser to sign in for profile '{profile}' …")
            print("    Sign in with the Google account that owns the YouTube channel you want.\n")
            flow = InstalledAppFlow.from_client_secrets_file(CLIENT_SECRETS_FILE, SCOPES)
            creds = flow.run_local_server(port=0)

        # Save token for future runs
        with open(token_file, "w") as f:
            f.write(creds.to_json())
        print(f"✅  Credentials saved to {token_file}\n")

    return build("youtube", "v3", credentials=creds)


def list_channels(youtube):
    """Print all YouTube channels accessible to the authenticated account."""
    # Fetch the authenticated user's own channels
    response = youtube.channels().list(
        part="snippet,statistics",
        mine=True,
        maxResults=50,
    ).execute()

    items = response.get("items", [])
    if not items:
        print("  No channels found for this account.")
        return

    print(f"\n{'─'*60}")
    print(f"  {'#':<4} {'Channel Name':<35} {'Subscribers':>12}  ID")
    print(f"{'─'*60}")
    for i, ch in enumerate(items, start=1):
        name  = ch["snippet"]["title"]
        cid   = ch["id"]
        subs  = ch["statistics"].get("subscriberCount", "hidden")
        if subs != "hidden":
            subs = f"{int(subs):,}"
        print(f"  {i:<4} {name:<35} {subs:>12}  {cid}")
    print(f"{'─'*60}\n")
    print("  To upload to one of these channels, sign in with the Google account")
    print("  that owns it. Use --profile to keep each channel's login separate.\n")

# ─── VIDEO UPLOAD ──────────────────────────────────────────────────────────────

def upload_video(youtube, video_path, title, description, tags, category_id,
                 privacy, publish_at=None):
    """
    Upload a single video to YouTube.

    Args:
        youtube:      Authorised YouTube API client
        video_path:   Absolute path to the video file
        title:        Video title (max 100 chars)
        description:  Video description (max 5000 chars)
        tags:         List of tag strings
        category_id:  YouTube category ID string
        privacy:      "public", "private", or "unlisted"
        publish_at:   ISO 8601 datetime string for scheduled publish (optional)
                      e.g. "2026-06-01T10:00:00Z"
                      Note: video must be set to "private" when scheduling.

    Returns:
        video_id (str) on success, None on failure
    """
    # Build the snippet
    snippet = {
        "title": title[:100],
        "description": description[:5000],
        "tags": tags,
        "categoryId": category_id,
    }

    # Build the status block
    status = {"privacyStatus": privacy}
    if publish_at:
        status["privacyStatus"] = "private"   # required for scheduling
        status["publishAt"] = publish_at
        status["selfDeclaredMadeForKids"] = False

    body = {
        "snippet": snippet,
        "status": status,
    }

    # Set up resumable upload
    media = MediaFileUpload(
        video_path,
        chunksize=1024 * 1024,   # 1 MB chunks
        resumable=True,
    )

    request = youtube.videos().insert(
        part="snippet,status",
        body=body,
        media_body=media,
    )

    # Execute with retry and progress bar
    response = None
    error = None
    retry = 0
    file_size = os.path.getsize(video_path)

    with tqdm(total=100, desc=f"  ↑ {os.path.basename(video_path)}", unit="%",
              bar_format="{l_bar}{bar}| {n_fmt}/{total_fmt}%") as pbar:
        prev_progress = 0
        while response is None:
            try:
                status_obj, response = request.next_chunk()
                if status_obj:
                    progress = int(status_obj.progress() * 100)
                    pbar.update(progress - prev_progress)
                    prev_progress = progress
            except HttpError as e:
                if e.resp.status in RETRIABLE_STATUS_CODES:
                    error = f"HTTP {e.resp.status}: {e.content}"
                else:
                    raise
            except Exception as e:
                error = str(e)

            if error:
                retry += 1
                if retry > MAX_RETRIES:
                    print(f"\n  ❌  Max retries exceeded: {error}")
                    return None
                wait = 2 ** retry
                print(f"\n  ⚠️   Upload error (retry {retry}/{MAX_RETRIES} in {wait}s): {error}")
                time.sleep(wait)
                error = None

        pbar.update(100 - prev_progress)

    video_id = response.get("id")
    return video_id

# ─── CSV READER ───────────────────────────────────────────────────────────────

def load_csv(csv_path):
    """
    Read the uploads CSV and return a list of video metadata dicts.

    Expected columns (case-insensitive):
      file          - filename (relative to --folder, or absolute path)
      title         - video title
      description   - video description  (optional, default "")
      tags          - comma-separated tags  (optional)
      category      - category name or ID  (optional, default "22" People & Blogs)
      privacy       - public / private / unlisted  (optional, default "private")
      schedule_time - ISO 8601 datetime e.g. 2026-06-01T10:00:00Z  (optional)
    """
    rows = []
    with open(csv_path, newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)
        # Normalise header names to lowercase, stripped
        reader.fieldnames = [h.strip().lower() for h in reader.fieldnames]
        for i, row in enumerate(reader, start=2):
            row = {k.strip().lower(): v.strip() for k, v in row.items() if k}
            if not row.get("file"):
                print(f"  ⚠️   Row {i}: 'file' is empty — skipping")
                continue
            rows.append(row)
    return rows

def resolve_category(value):
    """Return YouTube category ID from a name or numeric string."""
    if not value:
        return "22"  # default: People & Blogs
    if value.isdigit():
        return value
    # Case-insensitive name lookup
    for name, cid in CATEGORY_IDS.items():
        if name.lower() == value.lower():
            return cid
    print(f"  ⚠️   Unknown category '{value}' — defaulting to 'People & Blogs' (22)")
    return "22"

def parse_tags(raw):
    """Split a comma-separated tag string into a list."""
    if not raw:
        return []
    return [t.strip() for t in raw.split(",") if t.strip()]

# ─── MAIN ─────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Batch upload YouTube videos from a CSV file",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  # Upload to your default channel
  python youtube_uploader.py --csv videos.csv --folder ./videos

  # Upload to a specific channel profile
  python youtube_uploader.py --csv videos.csv --folder ./videos --profile gaming

  # See which channels are linked to a profile
  python youtube_uploader.py --list-channels --profile gaming

  # Dry run (no actual uploads)
  python youtube_uploader.py --csv videos.csv --folder ./videos --dry-run
        """,
    )
    parser.add_argument("--csv",    help="Path to the CSV metadata file")
    parser.add_argument("--folder", help="Folder that contains the video files")
    parser.add_argument("--profile", default="default",
                        help="Channel profile name (default: 'default'). "
                             "Each profile keeps its own login token so you can "
                             "switch between channels without re-authenticating. "
                             "Example: --profile gaming")
    parser.add_argument("--list-channels", action="store_true",
                        help="List all YouTube channels accessible to this profile and exit")
    parser.add_argument("--dry-run", action="store_true",
                        help="Validate CSV and file paths without actually uploading")
    args = parser.parse_args()

    # ── List channels mode ──
    if args.list_channels:
        print(f"🔐  Authenticating profile '{args.profile}' …")
        youtube = authenticate(args.profile)
        print(f"✅  Signed in.\n")
        print(f"📺  Channels accessible to profile '{args.profile}':")
        list_channels(youtube)
        sys.exit(0)

    if not args.csv or not args.folder:
        parser.error("--csv and --folder are required unless using --list-channels")

    # ── Validate paths ──
    if not os.path.isfile(args.csv):
        print(f"❌  CSV not found: {args.csv}")
        sys.exit(1)
    if not os.path.isdir(args.folder):
        print(f"❌  Folder not found: {args.folder}")
        sys.exit(1)

    # ── Load CSV ──
    print(f"📋  Loading {args.csv} …")
    rows = load_csv(args.csv)
    if not rows:
        print("❌  No valid rows found in CSV.")
        sys.exit(1)
    print(f"    Found {len(rows)} video(s) to process.\n")

    # ── Resolve file paths and validate ──
    valid_rows = []
    for row in rows:
        filename = row["file"]
        # Support absolute paths or paths relative to --folder
        path = filename if os.path.isabs(filename) else os.path.join(args.folder, filename)
        if not os.path.isfile(path):
            print(f"  ⚠️   File not found, skipping: {path}")
            continue
        row["_path"] = path
        valid_rows.append(row)

    if not valid_rows:
        print("❌  No valid video files found.")
        sys.exit(1)

    print(f"✅  {len(valid_rows)} file(s) validated.\n")

    if args.dry_run:
        print("🔍  Dry run — videos that would be uploaded:\n")
        for row in valid_rows:
            print(f"  • {row['_path']}")
            print(f"      Title    : {row.get('title', '(no title)')}")
            print(f"      Privacy  : {row.get('privacy', 'private')}")
            schedule = row.get("schedule_time", "")
            if schedule:
                print(f"      Scheduled: {schedule}")
            print()
        sys.exit(0)

    # ── Authenticate ──
    print(f"🔐  Authenticating profile '{args.profile}' …")
    youtube = authenticate(args.profile)
    print(f"✅  Authenticated as profile '{args.profile}'.\n")

    # ── Load already-uploaded files to skip duplicates ──
    log_path = os.path.join(os.path.dirname(args.csv), "upload_results.csv")
    already_done = set()
    existing_results = []
    if os.path.isfile(log_path):
        with open(log_path, newline="", encoding="utf-8") as f:
            for r in csv.DictReader(f):
                existing_results.append(r)
                if r.get("status") == "success":
                    already_done.add(r.get("file", ""))

    # ── Upload loop ──
    results = []
    for idx, row in enumerate(valid_rows, start=1):
        title       = row.get("title") or os.path.splitext(os.path.basename(row["_path"]))[0]
        description = row.get("description", "")
        tags        = parse_tags(row.get("tags", ""))
        category_id = resolve_category(row.get("category", ""))
        privacy     = row.get("privacy", "private").lower()
        publish_at  = row.get("schedule_time", "").strip() or None

        if privacy not in ("public", "private", "unlisted"):
            print(f"  ⚠️   Invalid privacy '{privacy}' — defaulting to 'private'")
            privacy = "private"

        if row["file"] in already_done:
            print(f"[{idx}/{len(valid_rows)}] ⏭️   Skipping (already uploaded): {row['file']}")
            continue

        print(f"[{idx}/{len(valid_rows)}] {title}")
        if publish_at:
            print(f"      Scheduled for: {publish_at}")

        video_id = upload_video(
            youtube,
            video_path=row["_path"],
            title=title,
            description=description,
            tags=tags,
            category_id=category_id,
            privacy=privacy,
            publish_at=publish_at,
        )

        if video_id:
            url = f"https://www.youtube.com/watch?v={video_id}"
            print(f"  ✅  Uploaded! → {url}\n")
            result = {"file": row["file"], "title": title, "video_id": video_id, "url": url, "status": "success"}
        else:
            print(f"  ❌  Upload failed for: {row['file']}\n")
            result = {"file": row["file"], "title": title, "video_id": "", "url": "", "status": "failed"}

        results.append(result)
        # Save after every video so progress survives a crash
        merged = {r["file"]: r for r in existing_results}
        for r in results:
            merged[r["file"]] = r
        with open(log_path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=["file", "title", "video_id", "url", "status"])
            writer.writeheader()
            writer.writerows(merged.values())

    # ── Summary ──
    success = sum(1 for r in results if r["status"] == "success")
    failed  = len(results) - success

    print("─" * 60)
    print(f"🎬  Upload complete: {success} succeeded, {failed} failed")

    # Save results log (merge with existing)
    merged = {r["file"]: r for r in existing_results}
    for r in results:
        merged[r["file"]] = r
    with open(log_path, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=["file", "title", "video_id", "url", "status"])
        writer.writeheader()
        writer.writerows(merged.values())
    print(f"📄  Results saved to: {log_path}\n")


if __name__ == "__main__":
    main()
