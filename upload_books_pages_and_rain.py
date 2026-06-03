#!/usr/bin/env python3
"""
Uploader for: Books Pages and Rain
------------------------------------
Runs the YouTube uploader pre-configured for the "Books Pages and Rain" channel.

First-time setup:
    python upload_books_pages_and_rain.py --setup

Upload videos:
    python upload_books_pages_and_rain.py

Edit videos_books_pages_and_rain.csv to add your videos before running.
"""

import subprocess
import sys
import os

CHANNEL_NAME   = "Books Pages and Rain"
PROFILE        = "books-pages-and-rain"
CSV_FILE       = "videos_books_pages_and_rain.csv"
VIDEOS_FOLDER  = "./videos bookspagesandrain"

def main():
    args = sys.argv[1:]

    # --setup: authenticate and show linked channel
    if "--setup" in args:
        print(f"🔐  Linking Google account for '{CHANNEL_NAME}' …")
        subprocess.run([
            sys.executable, "youtube_uploader.py",
            "--list-channels",
            "--profile", PROFILE,
        ])
        return

    # --dry-run passthrough
    extra = ["--dry-run"] if "--dry-run" in args else []

    # Check CSV exists
    if not os.path.isfile(CSV_FILE):
        print(f"❌  CSV not found: {CSV_FILE}")
        print(f"    Create it and add your video details, then run again.")
        sys.exit(1)

    # Check videos folder exists
    if not os.path.isdir(VIDEOS_FOLDER):
        print(f"❌  Videos folder not found: {VIDEOS_FOLDER}")
        print(f"    Create the folder and put your .mp4 files inside it.")
        sys.exit(1)

    print(f"📺  Uploading to: {CHANNEL_NAME}\n")
    subprocess.run([
        sys.executable, "youtube_uploader.py",
        "--csv",     CSV_FILE,
        "--folder",  VIDEOS_FOLDER,
        "--profile", PROFILE,
        *extra,
    ])

if __name__ == "__main__":
    main()
