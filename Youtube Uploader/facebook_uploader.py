"""
facebook_uploader.py — Core Facebook Page video upload engine.

Handles resumable uploads to the Facebook Graph API (v25.0), scheduled
publishing, and per-run results logging to skip already-uploaded videos.

Usage: imported by channel launcher scripts (e.g. upload_facebook.py).
Do not run directly.
"""

import csv
import json
import math
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests
from tqdm import tqdm

# ─── Constants ────────────────────────────────────────────────────────────────

GRAPH_API_VERSION = "v25.0"
GRAPH_BASE = f"https://graph.facebook.com/{GRAPH_API_VERSION}"
GRAPH_VIDEO_BASE = f"https://graph-video.facebook.com/{GRAPH_API_VERSION}"

CHUNK_SIZE = 10 * 1024 * 1024          # 10 MB per chunk
MAX_RETRIES = 10
RETRY_BASE_DELAY = 5                   # seconds (exponential backoff)
RESULTS_FILE = "upload_results_facebook.csv"

VALID_CATEGORIES = {
    "BEAUTY_FASHION", "BUSINESS", "CARS_TRUCKS", "COMEDY", "CUTE_ANIMALS",
    "ENTERTAINMENT", "FAMILY", "FOOD_HEALTH", "HOME", "LIFESTYLE", "MUSIC",
    "NEWS", "POLITICS", "SCIENCE", "SPORTS", "TECHNOLOGY", "VIDEO_GAMING",
    "OTHER",
}


# ─── Token helpers ─────────────────────────────────────────────────────────────

def load_credentials(creds_file: str) -> dict:
    """Load fb_app_credentials.json (app_id, app_secret)."""
    path = Path(creds_file)
    if not path.exists():
        print(f"\n❌  Credentials file not found: {creds_file}")
        print("    Run with --setup to create it.\n")
        sys.exit(1)
    with open(path) as f:
        return json.load(f)


def load_token(token_file: str) -> dict:
    """Load a saved token JSON (page_access_token, page_id, page_name)."""
    path = Path(token_file)
    if not path.exists():
        print(f"\n❌  Token file not found: {token_file}")
        print("    Run with --setup to authorise this channel.\n")
        sys.exit(1)
    with open(path) as f:
        return json.load(f)


def save_token(token_file: str, data: dict):
    with open(token_file, "w") as f:
        json.dump(data, f, indent=2)
    print(f"✅  Token saved to {token_file}")


def exchange_for_long_lived_token(app_id: str, app_secret: str,
                                   short_token: str) -> str:
    """Exchange a short-lived user token for a 60-day long-lived token."""
    resp = requests.get(
        f"{GRAPH_BASE}/oauth/access_token",
        params={
            "grant_type": "fb_exchange_token",
            "client_id": app_id,
            "client_secret": app_secret,
            "fb_exchange_token": short_token,
        },
        timeout=30,
    )
    resp.raise_for_status()
    data = resp.json()
    if "access_token" not in data:
        print(f"❌  Token exchange failed: {data}")
        sys.exit(1)
    return data["access_token"]


def get_page_access_token(user_token: str, page_id: str) -> str:
    """Get a permanent Page Access Token for a given Page ID."""
    resp = requests.get(
        f"{GRAPH_BASE}/{page_id}",
        params={
            "fields": "access_token,name",
            "access_token": user_token,
        },
        timeout=30,
    )
    resp.raise_for_status()
    data = resp.json()
    if "access_token" not in data:
        print(f"❌  Could not get page token: {data}")
        sys.exit(1)
    return data["access_token"], data.get("name", page_id)


def list_managed_pages(user_token: str) -> list:
    """Return a list of pages the user can manage (id + name)."""
    resp = requests.get(
        f"{GRAPH_BASE}/me/accounts",
        params={"access_token": user_token},
        timeout=30,
    )
    resp.raise_for_status()
    return resp.json().get("data", [])


# ─── Setup wizard ──────────────────────────────────────────────────────────────

def run_setup(creds_file: str, token_file: str):
    """
    Interactive first-time setup:
    1. Collect Meta App ID + Secret
    2. Collect a short-lived User Access Token (from Graph API Explorer)
    3. Exchange for long-lived token
    4. Let user pick their Page
    5. Get permanent Page Access Token
    6. Save everything
    """
    print("\n" + "═" * 60)
    print("  Facebook Uploader — First-time Setup")
    print("═" * 60)

    # ── App credentials ──────────────────────────────────────────
    print("""
Step 1: Meta App credentials
─────────────────────────────
You need a Meta Developer App. If you haven't created one yet:
  1. Go to https://developers.facebook.com/apps/
  2. Create a new app → choose "Business" type
  3. Add the "Facebook Login for Business" product
  4. Under App Settings → Basic, copy your App ID and App Secret
""")
    app_id = input("Enter your App ID: ").strip()
    app_secret = input("Enter your App Secret: ").strip()

    # ── Short-lived user token ────────────────────────────────────
    print(f"""
Step 2: Short-lived User Access Token
───────────────────────────────────────
  1. Go to https://developers.facebook.com/tools/explorer/
  2. Select your app from the dropdown
  3. Click "Generate Access Token"
  4. Grant these permissions:
       - pages_show_list
       - pages_read_engagement
       - pages_manage_posts
  5. Copy the token shown
""")
    short_token = input("Paste your User Access Token here: ").strip()

    # ── Exchange for long-lived token ─────────────────────────────
    print("\nExchanging for long-lived token (60 days)...")
    try:
        long_token = exchange_for_long_lived_token(app_id, app_secret,
                                                    short_token)
        print("✅  Long-lived token obtained.")
    except Exception as e:
        print(f"❌  Token exchange failed: {e}")
        sys.exit(1)

    # ── Pick a page ───────────────────────────────────────────────
    print("\nFetching your managed Pages...")
    pages = list_managed_pages(long_token)
    if not pages:
        print("❌  No Pages found for this account.")
        print("    Make sure pages_show_list permission was granted.\n")
        sys.exit(1)

    print("\nYour Pages:")
    for i, page in enumerate(pages):
        print(f"  [{i + 1}] {page['name']}  (ID: {page['id']})")

    choice = 0
    while choice < 1 or choice > len(pages):
        try:
            choice = int(input(f"\nSelect a page (1–{len(pages)}): "))
        except ValueError:
            pass

    selected = pages[choice - 1]
    page_id = selected["id"]
    page_name = selected["name"]

    # ── Get permanent page token ──────────────────────────────────
    print(f"\nGetting Page Access Token for '{page_name}'...")
    try:
        page_token, _ = get_page_access_token(long_token, page_id)
        print("✅  Permanent Page Access Token obtained.")
    except Exception as e:
        print(f"❌  Could not get Page token: {e}")
        sys.exit(1)

    # ── Save credentials and token ────────────────────────────────
    creds = {"app_id": app_id, "app_secret": app_secret}
    with open(creds_file, "w") as f:
        json.dump(creds, f, indent=2)
    print(f"✅  App credentials saved to {creds_file}")

    token_data = {
        "page_access_token": page_token,
        "page_id": page_id,
        "page_name": page_name,
        "obtained_at": datetime.now(timezone.utc).isoformat(),
    }
    save_token(token_file, token_data)

    print(f"""
═══════════════════════════════════════════════════════════════
  Setup complete for: {page_name}

  You can now run:
    python3 upload_facebook.py

  To test without uploading:
    python3 upload_facebook.py --dry-run
═══════════════════════════════════════════════════════════════
""")


# ─── Upload results log ────────────────────────────────────────────────────────

def load_uploaded_files(results_file: str) -> set:
    """Return a set of filenames already successfully uploaded."""
    uploaded = set()
    path = Path(results_file)
    if not path.exists():
        return uploaded
    with open(path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        for row in reader:
            if row.get("status") == "success":
                uploaded.add(row["file"])
    return uploaded


def log_result(results_file: str, row: dict):
    """Append one result row to the upload log CSV."""
    path = Path(results_file)
    file_exists = path.exists()
    fieldnames = ["file", "title", "video_id", "status", "error",
                  "uploaded_at"]
    with open(path, "a", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        if not file_exists:
            writer.writeheader()
        writer.writerow(row)


# ─── Resumable upload helpers ──────────────────────────────────────────────────

def _start_upload_session(app_id: str, user_token_or_page_token: str,
                           file_name: str, file_size: int) -> str:
    """
    Start a Resumable Upload session.
    Returns the upload session ID string, e.g. 'upload:XXXX'.
    """
    resp = requests.post(
        f"{GRAPH_BASE}/{app_id}/uploads",
        params={
            "file_name": file_name,
            "file_length": file_size,
            "file_type": "video/mp4",
            "access_token": user_token_or_page_token,
        },
        timeout=60,
    )
    resp.raise_for_status()
    data = resp.json()
    if "id" not in data:
        raise RuntimeError(f"Upload session start failed: {data}")
    return data["id"]  # e.g. "upload:AZSt..."


def _get_file_offset(upload_session_id: str, token: str) -> int:
    """Check current upload offset (used to resume interrupted uploads)."""
    resp = requests.get(
        f"{GRAPH_BASE}/{upload_session_id}",
        headers={"Authorization": f"OAuth {token}"},
        timeout=30,
    )
    resp.raise_for_status()
    data = resp.json()
    return int(data.get("file_offset", 0))


def _upload_chunk(upload_session_id: str, token: str,
                  chunk: bytes, offset: int) -> str | None:
    """
    Upload one chunk. Returns file handle string on final chunk success,
    None if more chunks remain.
    """
    resp = requests.post(
        f"{GRAPH_BASE}/{upload_session_id}",
        headers={
            "Authorization": f"OAuth {token}",
            "file_offset": str(offset),
        },
        data=chunk,
        timeout=300,
    )
    resp.raise_for_status()
    data = resp.json()
    return data.get("h")  # present only on the last chunk


def upload_video_file(app_id: str, page_token: str,
                      video_path: str) -> str:
    """
    Upload a video file using the Resumable Upload API.
    Returns the file handle string (h) to use when publishing.
    """
    file_size = os.path.getsize(video_path)
    file_name = os.path.basename(video_path)
    total_chunks = math.ceil(file_size / CHUNK_SIZE)

    print(f"  → Starting upload session for '{file_name}' "
          f"({file_size / 1_048_576:.1f} MB, {total_chunks} chunk(s))")

    session_id = _start_upload_session(app_id, page_token,
                                        file_name, file_size)

    file_handle = None
    with open(video_path, "rb") as f:
        with tqdm(total=file_size, unit="B", unit_scale=True,
                  desc="  Uploading", leave=False) as pbar:
            chunk_num = 0
            while True:
                # Resume if needed
                offset = _get_file_offset(session_id, page_token)
                f.seek(offset)
                chunk = f.read(CHUNK_SIZE)
                if not chunk:
                    break

                for attempt in range(MAX_RETRIES):
                    try:
                        result = _upload_chunk(session_id, page_token,
                                               chunk, offset)
                        pbar.update(len(chunk))
                        if result:
                            file_handle = result
                        break
                    except Exception as e:
                        if attempt < MAX_RETRIES - 1:
                            delay = RETRY_BASE_DELAY * (2 ** attempt)
                            print(f"\n  ⚠  Chunk error (attempt "
                                  f"{attempt + 1}/{MAX_RETRIES}): {e}. "
                                  f"Retrying in {delay}s...")
                            time.sleep(delay)
                        else:
                            raise RuntimeError(
                                f"Chunk upload failed after {MAX_RETRIES} "
                                f"attempts: {e}"
                            )
                chunk_num += 1
                if chunk_num >= total_chunks:
                    break

    if not file_handle:
        raise RuntimeError("Upload finished but no file handle was returned.")

    return file_handle


# ─── Publish helpers ───────────────────────────────────────────────────────────

def _parse_schedule_time(schedule_time_str: str) -> int:
    """Convert ISO 8601 UTC string to Unix timestamp."""
    dt = datetime.fromisoformat(schedule_time_str.replace("Z", "+00:00"))
    return int(dt.timestamp())


def publish_video(page_id: str, page_token: str,
                  file_handle: str, metadata: dict) -> str:
    """
    Publish a video to the Page using the uploaded file handle.
    Returns the video ID.
    """
    params: dict = {
        "access_token": page_token,
        "title": metadata["title"],
        "fbuploader_video_file_chunk": file_handle,
    }

    if metadata.get("description"):
        params["description"] = metadata["description"]

    category = metadata.get("content_category", "").strip().upper()
    if category and category in VALID_CATEGORIES:
        params["content_category"] = category

    schedule_time = metadata.get("schedule_time", "").strip()
    if schedule_time:
        ts = _parse_schedule_time(schedule_time)
        now_ts = int(time.time())
        if ts <= now_ts + 600:
            raise ValueError(
                f"schedule_time must be at least 10 minutes in the future. "
                f"Got: {schedule_time}"
            )
        params["published"] = "false"
        params["unpublished_content_type"] = "SCHEDULED"
        params["scheduled_publish_time"] = str(ts)
    else:
        published = metadata.get("published", "true").strip().lower()
        if published in ("false", "draft"):
            params["published"] = "false"
            params["unpublished_content_type"] = "DRAFT"
        else:
            params["published"] = "true"

    resp = requests.post(
        f"{GRAPH_VIDEO_BASE}/{page_id}/videos",
        data=params,
        timeout=120,
    )
    resp.raise_for_status()
    data = resp.json()
    if "id" not in data:
        raise RuntimeError(f"Publish call returned no video ID: {data}")
    return data["id"]


# ─── Main batch uploader ───────────────────────────────────────────────────────

def run_upload_batch(
    token_file: str,
    creds_file: str,
    csv_file: str,
    videos_folder: str,
    results_file: str = RESULTS_FILE,
    dry_run: bool = False,
):
    """
    Read the CSV, skip already-uploaded videos, and upload the rest.

    Args:
        token_file:     Path to saved token JSON.
        creds_file:     Path to fb_app_credentials.json.
        csv_file:       Path to video metadata CSV.
        videos_folder:  Folder containing the video files.
        results_file:   Path to upload results log (default: upload_results_facebook.csv).
        dry_run:        If True, validate and print without uploading.
    """
    creds = load_credentials(creds_file)
    token_data = load_token(token_file)

    app_id = creds["app_id"]
    page_token = token_data["page_access_token"]
    page_id = token_data["page_id"]
    page_name = token_data.get("page_name", page_id)

    print(f"\n{'═' * 60}")
    print(f"  Facebook Uploader — {page_name}")
    if dry_run:
        print("  MODE: DRY RUN (no videos will be uploaded)")
    print(f"{'═' * 60}\n")

    # Load already-uploaded files
    uploaded = load_uploaded_files(results_file)
    if uploaded:
        print(f"ℹ  {len(uploaded)} video(s) already in log — will skip.\n")

    # Read CSV
    csv_path = Path(csv_file)
    if not csv_path.exists():
        print(f"❌  CSV file not found: {csv_file}\n")
        sys.exit(1)

    with open(csv_path, newline="", encoding="utf-8-sig") as f:
        rows = list(csv.DictReader(f))

    if not rows:
        print("⚠  CSV is empty. Nothing to upload.\n")
        return

    to_upload = []
    skipped = 0
    for row in rows:
        filename = row.get("file", "").strip()
        if not filename:
            print(f"  ⚠  Row missing 'file' column — skipping: {row}")
            continue
        if filename in uploaded:
            skipped += 1
            continue
        to_upload.append(row)

    print(f"  CSV rows:   {len(rows)}")
    print(f"  Skipped:    {skipped}  (already uploaded)")
    print(f"  To upload:  {len(to_upload)}\n")

    if not to_upload:
        print("✅  Nothing new to upload.\n")
        return

    success_count = 0
    fail_count = 0

    for i, row in enumerate(to_upload, 1):
        filename = row["file"].strip()
        title = row.get("title", filename).strip()
        video_path = os.path.join(videos_folder, filename)

        print(f"[{i}/{len(to_upload)}] {title}")

        # Validate file exists
        if not os.path.exists(video_path):
            msg = f"File not found: {video_path}"
            print(f"  ❌  {msg}\n")
            log_result(results_file, {
                "file": filename, "title": title, "video_id": "",
                "status": "error", "error": msg,
                "uploaded_at": datetime.now(timezone.utc).isoformat(),
            })
            fail_count += 1
            continue

        if dry_run:
            sched = row.get("schedule_time", "").strip()
            sched_str = f"  schedule: {sched}" if sched else "  immediate publish"
            print(f"  ✔  [DRY RUN] Would upload '{filename}' → '{title}'")
            print(f"       {sched_str}\n")
            continue

        # Upload
        try:
            file_handle = upload_video_file(app_id, page_token, video_path)
            video_id = publish_video(page_id, page_token, file_handle, row)
            print(f"  ✅  Published — video ID: {video_id}\n")
            log_result(results_file, {
                "file": filename, "title": title, "video_id": video_id,
                "status": "success", "error": "",
                "uploaded_at": datetime.now(timezone.utc).isoformat(),
            })
            success_count += 1

        except Exception as e:
            print(f"  ❌  Failed: {e}\n")
            log_result(results_file, {
                "file": filename, "title": title, "video_id": "",
                "status": "error", "error": str(e),
                "uploaded_at": datetime.now(timezone.utc).isoformat(),
            })
            fail_count += 1

    # Summary
    print("─" * 60)
    if dry_run:
        print(f"  DRY RUN complete. {len(to_upload)} video(s) validated.")
    else:
        print(f"  Done.  ✅ {success_count} uploaded   ❌ {fail_count} failed")
        if fail_count:
            print(f"  Failed uploads are logged in: {results_file}")
            print("  Re-run the script to retry failed uploads.")
    print()
