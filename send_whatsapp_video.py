#!/usr/bin/env python3
"""
Twice-Daily WhatsApp Video Reel Sender for Black People Daily

Compresses the rendered 9:16 News Reel MP4 to fit comfortably under Meta's
16 MB WhatsApp Cloud API limit and sends it as a native video message to
WHATSAPP_ADMIN_PHONE at 8:00 AM and 8:00 PM Eastern (for 1-tap forwarding
to the public WhatsApp Channel).

Environment variables:
  WHATSAPP_ACCESS_TOKEN    (required to send)
  WHATSAPP_PHONE_NUMBER_ID (default: 1482498638285338)
  WHATSAPP_ADMIN_PHONE     (required to send, digits only e.g. 19172092042)
"""

import argparse
import datetime as dt
import json
import os
import shutil
import subprocess
import sys
import urllib.request
from pathlib import Path
from zoneinfo import ZoneInfo

DEFAULT_PHONE_NUMBER_ID = "1482498638285338"
TARGET_HOURS_ET = {8, 20}  # 8:00 AM & 8:00 PM Eastern
MAX_WA_BYTES = 14 * 1024 * 1024  # 14 MB safety margin under Meta's 16 MB limit
FFMPEG_BIN = shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"
STATE_FILE = Path("last_wa_video_slot.txt")


def current_et_slot() -> tuple[str, int]:
    now_et = dt.datetime.now(ZoneInfo("America/New_York"))
    slot = f"{now_et.strftime('%Y-%m-%d')}-{now_et.hour:02d}"
    return slot, now_et.hour


def compress_for_whatsapp(src_mp4: Path, dst_mp4: Path) -> Path:
    if src_mp4.stat().st_size <= MAX_WA_BYTES:
        return src_mp4

    cmd = [
        FFMPEG_BIN,
        "-y",
        "-i",
        str(src_mp4),
        "-c:v",
        "libx264",
        "-preset",
        "fast",
        "-crf",
        "28",
        "-vf",
        "scale=720:-2",
        "-c:a",
        "aac",
        "-b:a",
        "96k",
        "-movflags",
        "+faststart",
        str(dst_mp4),
    ]
    subprocess.run(cmd, check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return dst_mp4


def upload_whatsapp_media(phone_number_id: str, access_token: str, mp4_path: Path) -> str:
    boundary = "----BPDWhatsAppBoundary7MA4YWxkTrZu0gW"
    video_bytes = mp4_path.read_bytes()

    parts = [
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="messaging_product"\r\n\r\n'
        f"whatsapp\r\n",
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="type"\r\n\r\n'
        f"video/mp4\r\n",
        f"--{boundary}\r\n"
        f'Content-Disposition: form-data; name="file"; filename="{mp4_path.name}"\r\n'
        f"Content-Type: video/mp4\r\n\r\n",
    ]
    body = b"".join(p.encode("utf-8") for p in parts) + video_bytes + f"\r\n--{boundary}--\r\n".encode("utf-8")

    req = urllib.request.Request(
        f"https://graph.facebook.com/v21.0/{phone_number_id}/media",
        data=body,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": f"multipart/form-data; boundary={boundary}",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=120) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    media_id = data.get("id")
    if not media_id:
        raise RuntimeError(f"WhatsApp media upload failed: {data}")
    return str(media_id)


def send_whatsapp_video(
    phone_number_id: str,
    access_token: str,
    to: str,
    media_id: str,
    caption: str,
) -> dict:
    payload = {
        "messaging_product": "whatsapp",
        "recipient_type": "individual",
        "to": to,
        "type": "video",
        "video": {
            "id": media_id,
            "caption": caption[:1000],
        },
    }
    req = urllib.request.Request(
        f"https://graph.facebook.com/v21.0/{phone_number_id}/messages",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main() -> None:
    parser = argparse.ArgumentParser(description="Send BPD News Reel video to WhatsApp admin")
    parser.add_argument("--mp4", required=True, help="Path to rendered 9:16 MP4")
    parser.add_argument("--force", action="store_true", help="Send even outside 8 AM / 8 PM ET")
    args = parser.parse_args()

    access_token = os.environ.get("WHATSAPP_ACCESS_TOKEN", "").strip()
    phone_number_id = os.environ.get("WHATSAPP_PHONE_NUMBER_ID", DEFAULT_PHONE_NUMBER_ID).strip() or DEFAULT_PHONE_NUMBER_ID
    admin_phone = "".join(c for c in os.environ.get("WHATSAPP_ADMIN_PHONE", "") if c.isdigit())

    if not access_token or not admin_phone:
        print(json.dumps({"ok": True, "skipped": True, "reason": "WHATSAPP_ACCESS_TOKEN or WHATSAPP_ADMIN_PHONE missing"}))
        return

    slot, hour_et = current_et_slot()
    if not args.force:
        if hour_et not in TARGET_HOURS_ET:
            print(json.dumps({"ok": True, "skipped": True, "reason": f"hour_et={hour_et} not in {sorted(TARGET_HOURS_ET)}"}))
            return
        if STATE_FILE.exists() and STATE_FILE.read_text(encoding="utf-8").strip() == slot:
            print(json.dumps({"ok": True, "skipped": True, "reason": f"already sent for slot {slot}"}))
            return

    src_mp4 = Path(args.mp4)
    if not src_mp4.exists():
        raise FileNotFoundError(f"MP4 not found: {src_mp4}")

    compressed = src_mp4.with_name(f"{src_mp4.stem}_wa.mp4")
    send_path = compress_for_whatsapp(src_mp4, compressed)

    edition = "Morning" if hour_et < 15 else "Night"
    now_et = dt.datetime.now(ZoneInfo("America/New_York")).strftime("%b %d, %Y")
    caption = (
        f"*BLACK PEOPLE DAILY | {edition} Video Brief ({now_et})*\n"
        f"4 verified stories across the global diaspora.\n"
        f"Forward this straight to the WhatsApp Channel.\n"
        f"Full feed: https://blackpeopledaily.com"
    )

    media_id = upload_whatsapp_media(phone_number_id, access_token, send_path)
    result = send_whatsapp_video(phone_number_id, access_token, admin_phone, media_id, caption)
    STATE_FILE.write_text(slot + "\n", encoding="utf-8")

    print(
        json.dumps(
            {
                "ok": True,
                "sent": True,
                "slot": slot,
                "sizeBytes": send_path.stat().st_size,
                "mediaId": media_id,
                "messageId": (result.get("messages") or [{}])[0].get("id"),
            }
        )
    )


if __name__ == "__main__":
    main()
