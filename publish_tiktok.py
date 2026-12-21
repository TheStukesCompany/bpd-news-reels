#!/usr/bin/env python3
"""
TikTok Content Posting API v2 Publisher for Black People Daily

Uploads the rendered 9:16 vertical MP4 from publish_news_reel.py to TikTok
every hour. Gracefully skips (exit 0) if TIKTOK_ACCESS_TOKEN is not set so
the hourly Instagram Reels workflow is never disrupted.

Environment variables:
  TIKTOK_ACCESS_TOKEN   (required to publish)
  TIKTOK_REFRESH_TOKEN  (optional, auto-refreshes expired access token)
  TIKTOK_CLIENT_KEY     (optional, required if using refresh token)
  TIKTOK_CLIENT_SECRET  (optional, required if using refresh token)
  TIKTOK_PRIVACY_LEVEL  (optional, default: PUBLIC_TO_EVERYONE; use SELF_ONLY before app audit)
"""

import argparse
import json
import os
import sys
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

TIKTOK_INIT_URL = "https://open.tiktokapis.com/v2/post/publish/video/init/"
TIKTOK_TOKEN_URL = "https://open.tiktokapis.com/v2/oauth/token/"
DEFAULT_CHUNK_SIZE = 10 * 1024 * 1024  # 10 MB


def refresh_access_token(client_key: str, client_secret: str, refresh_token: str) -> str:
    data = urllib.parse.urlencode(
        {
            "client_key": client_key,
            "client_secret": client_secret,
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
        }
    ).encode("utf-8")
    req = urllib.request.Request(
        TIKTOK_TOKEN_URL,
        data=data,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        payload = json.loads(resp.read().decode("utf-8"))
    token = payload.get("access_token")
    if not token:
        raise RuntimeError(f"TikTok token refresh failed: {payload}")
    return token


def init_video_upload(
    access_token: str,
    title: str,
    video_size: int,
    privacy_level: str,
) -> dict:
    chunk_size = min(DEFAULT_CHUNK_SIZE, video_size)
    total_chunks = max(1, (video_size + chunk_size - 1) // chunk_size)

    body = {
        "post_info": {
            "title": title[:2200],
            "privacy_level": privacy_level,
            "disable_duet": False,
            "disable_comment": False,
            "disable_stitch": False,
        },
        "source_info": {
            "source": "FILE_UPLOAD",
            "video_size": video_size,
            "chunk_size": chunk_size,
            "total_chunk_count": total_chunks,
        },
    }

    req = urllib.request.Request(
        TIKTOK_INIT_URL,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json; charset=UTF-8",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def upload_video_chunks(upload_url: str, mp4_path: Path, chunk_size: int) -> None:
    video_size = mp4_path.stat().st_size
    with mp4_path.open("rb") as f:
        offset = 0
        while offset < video_size:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            end = offset + len(chunk) - 1
            req = urllib.request.Request(
                upload_url,
                data=chunk,
                headers={
                    "Content-Type": "video/mp4",
                    "Content-Length": str(len(chunk)),
                    "Content-Range": f"bytes {offset}-{end}/{video_size}",
                },
                method="PUT",
            )
            with urllib.request.urlopen(req, timeout=120) as resp:
                if resp.status not in (200, 201, 206):
                    raise RuntimeError(f"TikTok chunk upload failed: HTTP {resp.status}")
            offset += len(chunk)


def main() -> None:
    parser = argparse.ArgumentParser(description="Publish BPD News Reel to TikTok")
    parser.add_argument("--mp4", required=True, help="Path to rendered 9:16 MP4")
    parser.add_argument("--title", default="Black People Daily | Hourly Diaspora Brief #BlackPeopleDaily #BlackNews")
    args = parser.parse_args()

    access_token = os.environ.get("TIKTOK_ACCESS_TOKEN", "").strip()
    refresh_token = os.environ.get("TIKTOK_REFRESH_TOKEN", "").strip()
    client_key = os.environ.get("TIKTOK_CLIENT_KEY", "").strip()
    client_secret = os.environ.get("TIKTOK_CLIENT_SECRET", "").strip()
    privacy_level = os.environ.get("TIKTOK_PRIVACY_LEVEL", "PUBLIC_TO_EVERYONE").strip() or "PUBLIC_TO_EVERYONE"

    if not access_token and not (refresh_token and client_key and client_secret):
        print(json.dumps({"ok": True, "skipped": True, "reason": "TIKTOK_ACCESS_TOKEN not configured"}))
        return

    mp4_path = Path(args.mp4)
    if not mp4_path.exists():
        raise FileNotFoundError(f"MP4 not found: {mp4_path}")

    if refresh_token and client_key and client_secret:
        try:
            access_token = refresh_access_token(client_key, client_secret, refresh_token)
        except Exception as err:
            if not access_token:
                raise
            print(f"[tiktok] Refresh failed, falling back to existing access_token: {err}", file=sys.stderr)

    video_size = mp4_path.stat().st_size
    chunk_size = min(DEFAULT_CHUNK_SIZE, video_size)
    init_resp = init_video_upload(access_token, args.title, video_size, privacy_level)
    data = init_resp.get("data") or {}
    upload_url = data.get("upload_url")
    publish_id = data.get("publish_id")

    if not upload_url:
        raise RuntimeError(f"TikTok init missing upload_url: {init_resp}")

    upload_video_chunks(upload_url, mp4_path, chunk_size)
    print(json.dumps({"ok": True, "published": True, "publishId": publish_id, "privacyLevel": privacy_level}))


if __name__ == "__main__":
    main()
