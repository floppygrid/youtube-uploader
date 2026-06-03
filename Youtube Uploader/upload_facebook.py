"""
upload_facebook.py — Launcher for your Facebook Page.

Usage:
  python3 upload_facebook.py              # Upload new videos from CSV
  python3 upload_facebook.py --dry-run   # Validate without uploading
  python3 upload_facebook.py --setup     # First-time authorisation
"""

import argparse
import sys

from facebook_uploader import run_setup, run_upload_batch

# ─── Channel config ────────────────────────────────────────────────────────────
# Edit these three lines to match your channel/page.

PROFILE_NAME   = "my-facebook-page"          # short identifier (used in token filename)
CSV_FILE       = "videos_facebook.csv"        # metadata CSV
VIDEOS_FOLDER  = "videos_facebook"            # folder containing your video files

# ─── Derived paths (no need to edit below) ────────────────────────────────────

CREDS_FILE     = "fb_app_credentials.json"   # shared across all channels
TOKEN_FILE     = f"token_{PROFILE_NAME}.json"
RESULTS_FILE   = "upload_results_facebook.csv"

# ──────────────────────────────────────────────────────────────────────────────

def main():
    parser = argparse.ArgumentParser(
        description="Upload videos to your Facebook Page."
    )
    parser.add_argument(
        "--setup",
        action="store_true",
        help="Run first-time authorisation for this channel.",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate CSV and files without uploading anything.",
    )
    args = parser.parse_args()

    if args.setup:
        run_setup(
            creds_file=CREDS_FILE,
            token_file=TOKEN_FILE,
        )
        sys.exit(0)

    run_upload_batch(
        token_file=TOKEN_FILE,
        creds_file=CREDS_FILE,
        csv_file=CSV_FILE,
        videos_folder=VIDEOS_FOLDER,
        results_file=RESULTS_FILE,
        dry_run=args.dry_run,
    )


if __name__ == "__main__":
    main()
