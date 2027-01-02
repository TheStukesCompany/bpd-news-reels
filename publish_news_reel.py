#!/usr/bin/env python3
"""
Black People Daily — 4-Story Motion News Reel Generator & Publisher
Renders a 44-second 9:16 silent H.264 MP4 Reel (1080x1920 @ 30fps):
  - 0–2s   (60 frames): Broadcast Opener
  - 2–42s  (4 x 300 frames): 4 live cross-region stories, 10.0 seconds per story,
    each rendered across one of the 4 reference motion styles with freshly
    randomized CC0/Public Domain stills from location_stills/manifest.json.
  - 42–44s (60 frames): Black People Daily Outro Seal

Usage:
  python3 publish_news_reel.py            # Fetch live feed & render MP4 locally
  python3 publish_news_reel.py --publish  # Render, upload via Drive, publish Reel to IG
"""

import argparse
import datetime as dt
import json
import math
import os
import random
import re
import shutil
import subprocess
import sys
import time
import urllib.parse
import urllib.request
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

BASE_DIR = Path(__file__).resolve().parent
sys.path.insert(0, str(BASE_DIR))

from render_motion_promos import (
    BLOCKED_TERMS,
    BORDER_STRONG,
    BRIGHT_TERRA,
    ELEVATED,
    EMERALD,
    FPS,
    GOLD,
    H,
    INK,
    IVORY,
    LOGO_WHITE,
    MANIFEST_PATH,
    OBSIDIAN,
    PARCHMENT,
    SECONDARY,
    SUBTLE,
    SURFACE,
    TERRACOTTA,
    W,
    crop_cover,
    draw_3d_text,
    draw_location_badge,
    draw_masked_line,
    draw_outro_slide,
    draw_pill,
    ease_out_cubic,
    lerp,
    load_fonts,
    load_logo,
    pipe_ffmpeg,
    prepare_still,
)

FEED_URL = "https://black-people-daily-web--black-people-daily.us-central1.hosted.app/api/feed"
REELS_DIR = BASE_DIR / "reels"
AUDIO_DIR = BASE_DIR / "assets" / "audio"
AUDIO_EXTENSIONS = {".mp3", ".wav", ".m4a", ".aac", ".ogg", ".flac"}
LAST_AUDIO_PATH = BASE_DIR / "last_audio_track.txt"
FFMPEG_BIN = shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"
HISTORY_PATH = BASE_DIR / "reel_history.json"
IG_USER_ID = "17841469841876722"
FIREBASE_BIN = "/usr/local/bin/firebase"
GDRIVE_BIN = "gdrive"


def list_audio_library() -> list[Path]:
    """Return sorted audio files available in assets/audio."""
    if not AUDIO_DIR.exists():
        return []
    return sorted(
        p for p in AUDIO_DIR.iterdir()
        if p.is_file() and p.suffix.lower() in AUDIO_EXTENSIONS
    )


def pick_random_audio(rng: random.Random) -> Path | None:
    """Pick a random track from the library while avoiding back-to-back repeats."""
    tracks = list_audio_library()
    if not tracks:
        return None
    last_name = ""
    if LAST_AUDIO_PATH.exists():
        last_name = LAST_AUDIO_PATH.read_text(encoding="utf-8").strip()
    candidates = [t for t in tracks if t.name != last_name] if len(tracks) > 1 and last_name else tracks
    chosen = rng.choice(candidates or tracks)
    LAST_AUDIO_PATH.write_text(chosen.name + "\n", encoding="utf-8")
    return chosen


def attach_audio_track(silent_mp4: Path, audio_path: Path, out_mp4: Path) -> None:
    """Mux background soundtrack with 0.6s fade-in and 2.0s fade-out across the 44s Reel."""
    cmd = [
        FFMPEG_BIN,
        "-y",
        "-i",
        str(silent_mp4),
        "-stream_loop",
        "-1",
        "-i",
        str(audio_path),
        "-map",
        "0:v:0",
        "-map",
        "1:a:0",
        "-c:v",
        "copy",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-af",
        "afade=t=in:st=0:d=0.6,afade=t=out:st=42:d=2",
        "-shortest",
        "-movflags",
        "+faststart",
        str(out_mp4),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"ffmpeg audio mux failed ({proc.returncode}): {proc.stderr[-1200:]}")

REGION_LABELS = {
    "us": "BLACK AMERICA",
    "caribbean": "THE CARIBBEAN",
    "africa": "AFRICA",
    "brazil": "BRAZIL & SOUTH AMERICA",
    "europe": "BLACK EUROPE",
    "asia": "ASIA & GLOBAL",
    "australia": "AFRICAN-AUSTRALIAN",
}


def strip_em_dashes(text: str = "") -> str:
    cleaned = re.sub(r"\s*\u2014\s*", ", ", str(text))
    cleaned = re.sub(r",\s*,+", ", ", cleaned)
    return re.sub(r"\s{2,}", " ", cleaned).strip()


def is_blocked(story: dict) -> bool:
    blob = f"{story.get('title', '')} {story.get('summary', '')} {story.get('url', '')}".lower()
    return any(term in blob for term in BLOCKED_TERMS)


def load_recent_urls(days: int = 3) -> set[str]:
    if not HISTORY_PATH.exists():
        return set()
    try:
        items = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
        cutoff = time.time() - days * 86400
        return {
            str(it.get("url", "")).strip().lower()
            for it in items
            if float(it.get("ts", 0)) >= cutoff
        }
    except Exception:
        return set()


def save_history(stories: list[dict], ig_media_id: str | None) -> None:
    existing = []
    if HISTORY_PATH.exists():
        try:
            existing = json.loads(HISTORY_PATH.read_text(encoding="utf-8"))
        except Exception:
            existing = []
    now_ts = time.time()
    for s in stories:
        existing.append({"url": s["url"], "title": s["title"], "ts": now_ts, "igMediaId": ig_media_id})
    cutoff = now_ts - 14 * 86400
    trimmed = [it for it in existing if float(it.get("ts", 0)) >= cutoff]
    HISTORY_PATH.write_text(json.dumps(trimmed, indent=2), encoding="utf-8")


def fetch_four_stories() -> list[dict]:
    req = urllib.request.Request(FEED_URL, headers={"User-Agent": "BPD-MotionReel/1.0"})
    with urllib.request.urlopen(req, timeout=25) as resp:
        feed = json.loads(resp.read().decode("utf-8"))

    recent = load_recent_urls(3)
    pool = [*(feed.get("digest") or []), *(feed.get("stories") or [])]
    eligible = [
        s for s in pool
        if s.get("title") and s.get("url") and not is_blocked(s) and s["url"].strip().lower() not in recent
    ]
    if len(eligible) < 4:
        eligible = [s for s in pool if s.get("title") and s.get("url") and not is_blocked(s)]

    picked = []
    seen_urls = set()
    used_regions = set()

    # Pass 1: maximize regional diversity across the 4 stories
    for s in eligible:
        u = s["url"].strip().lower()
        if u in seen_urls or s.get("region") in used_regions:
            continue
        picked.append(s)
        seen_urls.add(u)
        used_regions.add(s.get("region"))
        if len(picked) == 4:
            break

    # Pass 2: fill any remaining slots up to 4
    for s in eligible:
        if len(picked) == 4:
            break
        u = s["url"].strip().lower()
        if u not in seen_urls:
            picked.append(s)
            seen_urls.add(u)

    if len(picked) < 4:
        raise RuntimeError(f"Expected 4 eligible stories from live feed, found {len(picked)}")
    return picked


def wrap_lines(draw: ImageDraw.Draw, text: str, font, max_w: int, max_lines: int) -> list[str]:
    words = strip_em_dashes(text).split()
    lines: list[str] = []
    cur = ""
    for word in words:
        cand = f"{cur} {word}".strip()
        bw = draw.textbbox((0, 0), cand, font=font)[2]
        if bw <= max_w or not cur:
            cur = cand
        else:
            lines.append(cur)
            cur = word
            if len(lines) == max_lines:
                break
    if cur and len(lines) < max_lines:
        lines.append(cur)
    elif cur and len(lines) == max_lines and words:
        last = lines[-1]
        while draw.textbbox((0, 0), last + "...", font=font)[2] > max_w and " " in last:
            last = last.rsplit(" ", 1)[0]
        if len(" ".join(lines).split()) < len(words):
            lines[-1] = last.rstrip(".,;:") + "..."
    return lines


def draw_lines(draw: ImageDraw.Draw, x: int, y: int, lines: list[str], font, fill, line_gap: int = 12) -> int:
    cur_y = y
    for line in lines:
        bbox = draw.textbbox((0, 0), line, font=font)
        h = bbox[3] - bbox[1]
        draw.text((x, cur_y - bbox[1]), line, font=font, fill=fill)
        cur_y += h + line_gap
    return cur_y


def draw_reading_progress(draw: ImageDraw.Draw, lf: int, total: int, dark: bool, story_num: int, fonts: dict):
    sec_left = max(1, math.ceil((total - lf) / FPS))
    label = f"STORY {story_num} OF 4  ·  00:{sec_left:02d}"
    label_color = GOLD if dark else TERRACOTTA
    track_bg = (45, 38, 31) if dark else (223, 213, 198)
    fill_fg = BRIGHT_TERRA if dark else TERRACOTTA

    draw.text((64, 1488), label, font=fonts["mono_sm"], fill=label_color)
    draw.text((776, 1488), "BLACKPEOPLEDAILY.COM", font=fonts["mono_sm"], fill=IVORY if dark else INK)
    bar_w = 952
    draw.rounded_rectangle([64, 1528, 64 + bar_w, 1542], radius=7, fill=track_bg)
    prog_w = max(18, int((lf / max(1, total - 1)) * bar_w))
    draw.rounded_rectangle([64, 1528, 64 + prog_w, 1542], radius=7, fill=fill_fg)


def build_reel_caption(stories: list[dict]) -> str:
    date_str = dt.datetime.now().strftime("%b %d, %Y")
    lines = [
        f"Black People Daily | 4-Story Global News Reel ({date_str})",
        "",
    ]
    for idx, s in enumerate(stories, start=1):
        reg = REGION_LABELS.get(s.get("region", ""), "GLOBAL SIXTH REGION")
        lines.append(f"{idx}. {strip_em_dashes(s['title'])} ({strip_em_dashes(s['publisherName'])}, {reg})")
    lines.extend([
        "",
        "Get these stories in your inbox free: blackpeopledaily.substack.com (link in bio).",
        "Read all seven regions and listen to the Daily Audio Briefing free at blackpeopledaily.com.",
        "",
        "#BlackPeopleDaily #GlobalBlackNews #AfricanDiaspora #BlackJournalism",
    ])
    return strip_em_dashes("\n".join(lines)).replace(", ", ", ")


def render_news_reel(stories: list[dict], stills: list[dict], out_path: Path) -> None:
    fonts = load_fonts()
    # Slightly tuned readable news fonts for clean 10-second on-screen consumption
    font_head = ImageFont.truetype(str(BASE_DIR / "assets/fonts/Fraunces-Bold.ttf"), 56)
    font_head_sm = ImageFont.truetype(str(BASE_DIR / "assets/fonts/Fraunces-Bold.ttf"), 50)
    font_body = ImageFont.truetype(str(BASE_DIR / "assets/fonts/PlusJakartaSans-SemiBold.ttf"), 32)
    font_3d_sm = ImageFont.truetype(str(BASE_DIR / "assets/fonts/BarlowCondensed-BlackItalic.ttf"), 88)
    logo_w = load_logo(LOGO_WHITE, 250)

    intro_frames = 60          # 2s
    story_frames = 300         # 10.0s per story x 4 = 40s
    outro_frames = 60          # 2s
    total = intro_frames + 4 * story_frames + outro_frames  # 1320 frames = 44.0s

    def frames():
        for f in range(total):
            # ── 0-2s: Broadcast Intro ────────────────────────────────────────
            if f < intro_frames:
                canvas = Image.new("RGB", (W, H), OBSIDIAN)
                draw = ImageDraw.Draw(canvas)
                still0 = stills[0 % len(stills)]
                bg = crop_cover(still0["image"], W, H, zoom=lerp(1.20, 1.08, f / intro_frames), brightness=0.35, contrast=1.18)
                draw = ImageDraw.Draw(bg)
                p = ease_out_cubic(min(1.0, f / 24.0))
                ox = int((1.0 - p) * -320)
                draw.polygon([(40 + ox, 760), (960 + ox, 760), (930 + ox, 900), (10 + ox, 900)], fill=TERRACOTTA)
                draw.text((76 + ox, 778), "GLOBAL NEWS REEL", font=fonts["cond_800"], fill=PARCHMENT)
                draw.polygon([(80 - ox, 912), (980 - ox, 912), (950 - ox, 1020), (50 - ox, 1020)], fill=PARCHMENT)
                draw.text((110 - ox, 932), "4 STORIES · 40 SECONDS", font=fonts["mono_md"], fill=INK)
                draw.text((64, 130), "BLACK PEOPLE DAILY", font=fonts["mono_md"], fill=GOLD)
                yield bg
                continue

            # ── 42-44s: Outro ────────────────────────────────────────────────
            if f >= intro_frames + 4 * story_frames:
                lf = f - (intro_frames + 4 * story_frames)
                canvas = Image.new("RGB", (W, H), OBSIDIAN)
                draw_outro_slide(canvas, fonts, logo_w, lf / 28.0, bg_rgb=OBSIDIAN)
                yield canvas
                continue

            # ── 2-42s: 4 x 10-Second Stories Rotating Across 4 Styles ────────
            sf = f - intro_frames
            s_idx = sf // story_frames
            lf = sf % story_frames
            lt = lf / story_frames

            story = stories[s_idx]
            still = stills[(s_idx + 1) % len(stills)]
            reg_label = REGION_LABELS.get(story.get("region", ""), "GLOBAL SIXTH REGION")
            pub = strip_em_dashes(story.get("publisherName", "Verified Wire")).upper()
            title = strip_em_dashes(story["title"])
            summary = strip_em_dashes(story.get("summary", ""))

            # Style 0: Urban Night Motion Over Dark Still
            if s_idx == 0:
                zoom = lerp(1.16, 1.03, ease_out_cubic(min(1.0, lt * 1.3)))
                bg = crop_cover(still["image"], W, H, zoom=zoom, pan_x=lerp(0.4, 0.6, lt), brightness=0.36, contrast=1.14)
                draw = ImageDraw.Draw(bg)
                draw.rectangle([0, 0, W, 195], fill=OBSIDIAN)
                draw.rectangle([0, 620, W, H], fill=(14, 12, 10))
                draw.text((64, 120), f"STORY 01 / 04 · {reg_label}", font=fonts["mono_md"], fill=GOLD)
                draw_location_badge(draw, 64, 520, still["city"], still["region"], fonts)

                draw.polygon([(64, 650), (490, 650), (470, 720), (44, 720)], fill=TERRACOTTA)
                draw.text((78, 668), pub[:24], font=fonts["mono_sm"], fill=PARCHMENT)

                t_lines = wrap_lines(draw, title, font_head, 940, 4)
                next_y = draw_lines(draw, 64, 765, t_lines, font_head, IVORY, line_gap=14)
                s_lines = wrap_lines(draw, summary, font_body, 940, 5)
                draw_lines(draw, 64, next_y + 28, s_lines, font_body, (212, 202, 188), line_gap=12)

                if lf < 7:
                    sx = int(lerp(0, W + 400, lf / 7.0))
                    draw.polygon([(sx - 380, 0), (sx, 0), (sx - 260, H), (sx - 640, H)], fill=BRIGHT_TERRA)
                draw_reading_progress(draw, lf, story_frames, True, 1, fonts)
                yield bg

            # Style 1: Trendy Day Broadsheet Split
            elif s_idx == 1:
                canvas = Image.new("RGB", (W, H), PARCHMENT)
                draw = ImageDraw.Draw(canvas)
                enter = ease_out_cubic(min(1.0, lf / 22.0))
                photo = crop_cover(still["image"], 952, 540, zoom=lerp(1.03, 1.13, lt))
                py = int(lerp(-580, 140, enter))
                canvas.paste(photo, (64, py))
                draw.rectangle([64, py, 1016, py + 540], outline=INK, width=4)
                draw_location_badge(draw, 84, py + 455, still["city"], still["region"], fonts)

                draw.rectangle([64, 725, 430, 772], fill=EMERALD)
                draw.text((84, 736), f"● STORY 02 / {reg_label[:16]}", font=fonts["mono_sm"], fill=PARCHMENT)
                draw.text((460, 736), pub[:26], font=fonts["mono_sm"], fill=TERRACOTTA)

                t_lines = wrap_lines(draw, title, font_head, 952, 4)
                next_y = draw_lines(draw, 64, 815, t_lines, font_head, INK, line_gap=14)
                s_lines = wrap_lines(draw, summary, font_body, 952, 5)
                draw_lines(draw, 64, next_y + 26, s_lines, font_body, SECONDARY, line_gap=12)
                draw_reading_progress(draw, lf, story_frames, False, 2, fonts)
                yield canvas

            # Style 2: 3D Depth Header Over Slow Push-In Still
            elif s_idx == 2:
                zoom = lerp(1.00, 1.14, lt)
                bg = crop_cover(still["image"], W, H, zoom=zoom, pan_x=0.5, pan_y=0.45, brightness=0.38, contrast=1.18)
                draw = ImageDraw.Draw(bg)
                draw.rectangle([0, 0, W, 195], fill=OBSIDIAN)
                draw.text((64, 120), f"● {still['city'].upper()} · {reg_label}", font=fonts["mono_sm"], fill=GOLD)

                draw_3d_text(draw, W // 2, 330, "DISPATCH 03", font_3d_sm, depth=14, dx_step=-2, dy_step=3, progress=min(1.0, lf / 22.0))

                t_lines = wrap_lines(draw, title, font_head, 880, 4)
                s_lines = wrap_lines(draw, summary, font_body, 880, 5)
                est_end_y = 600 + len(t_lines) * 70 + 30 + len(s_lines) * 46 + 44
                card_bottom = min(1410, max(920, est_end_y))

                draw.rounded_rectangle([54, 470, 1026, card_bottom], radius=16, fill=ELEVATED, outline=TERRACOTTA, width=3)
                draw.rectangle([90, 515, 490, 560], fill=TERRACOTTA)
                draw.text((108, 526), f"SOURCE: {pub[:20]}", font=fonts["mono_sm"], fill=PARCHMENT)

                next_y = draw_lines(draw, 90, 600, t_lines, font_head, IVORY, line_gap=14)
                draw_lines(draw, 90, next_y + 30, s_lines, font_body, (206, 196, 182), line_gap=12)
                draw_reading_progress(draw, lf, story_frames, True, 3, fonts)
                yield bg

            # Style 3: Modern Clean Broadsheet Kinetic Typography
            else:
                canvas = Image.new("RGB", (W, H), PARCHMENT)
                draw = ImageDraw.Draw(canvas)
                draw.text((64, 125), f"STORY 04 / 04 · {reg_label}", font=fonts["mono_md"], fill=TERRACOTTA)
                rule_w = int(ease_out_cubic(min(1.0, lf / 22.0)) * 952)
                draw.rectangle([64, 175, 64 + rule_w, 179], fill=INK)
                draw.rectangle([64, 185, 64 + rule_w, 187], fill=BORDER_STRONG)

                inset = crop_cover(still["image"], 952, 430, zoom=lerp(1.02, 1.12, lt))
                canvas.paste(inset, (64, 220))
                draw.rectangle([64, 220, 1016, 650], outline=INK, width=2)
                draw_location_badge(draw, 84, 565, still["city"], still["region"], fonts)

                t_lines = wrap_lines(draw, title, font_head_sm, 952, 4)
                cur_y = 700
                for idx_l, line in enumerate(t_lines):
                    draw_masked_line(canvas, 64, cur_y, line, font_head_sm, INK, (lf - idx_l * 5) / 18.0)
                    cur_y += 64

                draw.rectangle([64, cur_y + 24, 70, cur_y + 275], fill=TERRACOTTA)
                s_lines = wrap_lines(draw, summary, font_body, 916, 5)
                draw_lines(draw, 94, cur_y + 30, s_lines, font_body, SECONDARY, line_gap=12)
                draw.text((94, cur_y + 242), f"WIRE SOURCE: {pub[:28]}", font=fonts["mono_sm"], fill=TERRACOTTA)
                draw_reading_progress(draw, lf, story_frames, False, 4, fonts)
                yield canvas

    pipe_ffmpeg(out_path, frames)


def render_reel_cover(stories: list[dict], still: dict, out_png: Path) -> None:
    """
    Renders an algorithm-optimized 1080x1920 (9:16) Instagram Reels Cover PNG.
    Keeps all key visual hooks strictly within Instagram's center 4:5 profile-grid
    safe window (y=320..1580) with bold contrast for Explore & Feed CTR.
    """
    fonts = load_fonts()
    font_cover_head = ImageFont.truetype(str(BASE_DIR / "assets/fonts/Fraunces-Bold.ttf"), 60)
    logo_w = load_logo(LOGO_WHITE, 165)

    bg = crop_cover(still["image"], W, H, zoom=1.08, pan_x=0.5, pan_y=0.45, brightness=0.44, contrast=1.18).convert("RGBA")

    # Apply subtle dark editorial scrim across center safe window + heavy top/bottom edge scrims
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    od = ImageDraw.Draw(overlay)
    od.rectangle([0, 0, W, 300], fill=(14, 12, 10, 220))
    od.rectangle([0, 300, W, 1590], fill=(14, 12, 10, 115))
    od.rectangle([0, 1590, W, H], fill=(14, 12, 10, 230))
    # Subtle framed center broadsheet card backing inside 4:5 safe zone
    od.rounded_rectangle([54, 340, W - 54, 1560], radius=24, fill=(14, 12, 10, 175), outline=(224, 122, 79, 170), width=3)

    canvas = Image.alpha_composite(bg, overlay).convert("RGB")
    draw = ImageDraw.Draw(canvas)

    # Masthead Lockup inside safe window
    canvas.paste(logo_w, ((W - logo_w.width) // 2, 395), logo_w)
    brand_txt = "BLACK PEOPLE DAILY"
    bw = draw.textbbox((0, 0), brand_txt, font=fonts["mono_md"])[2]
    draw.text(((W - bw) // 2, 526), brand_txt, font=fonts["mono_md"], fill=GOLD)

    # High-contrast Hook Pill
    hook_txt = "●  4 GLOBAL STORIES · 40 SEC"
    draw_pill(draw, W // 2, 636, hook_txt, fonts["mono_md"], bg=TERRACOTTA, fg=PARCHMENT, pad_x=38, pad_y=16)

    # Lead Headline Hook (centered lines cleanly wrapped inside safe card)
    lead_title = strip_em_dashes(stories[0]["title"])
    t_lines = wrap_lines(draw, lead_title, font_cover_head, 860, 4)
    cur_y = 740
    for line in t_lines:
        lb = draw.textbbox((0, 0), line, font=font_cover_head)
        lw = lb[2] - lb[0]
        lh = lb[3] - lb[1]
        draw.text(((W - lw) // 2 - lb[0], cur_y - lb[1]), line, font=font_cover_head, fill=IVORY)
        cur_y += lh + 18

    # Covered Regions Pill Strip + City Location Stamp
    regions_seen = []
    for s in stories:
        lbl = REGION_LABELS.get(s.get("region", ""), "GLOBAL").replace(" & SOUTH AMERICA", "").replace("THE ", "")
        if lbl not in regions_seen:
            regions_seen.append(lbl)
    region_line = " · ".join(regions_seen[:4])
    rw = draw.textbbox((0, 0), region_line, font=fonts["mono_sm"])[2]
    draw.text(((W - rw) // 2, 1225), region_line, font=fonts["mono_sm"], fill=GOLD)

    city_label = f"● {still['city'].upper()} · {still['region'].upper()}"
    cw = draw.textbbox((0, 0), city_label, font=fonts["mono_sm"])[2]
    draw.text(((W - cw) // 2, 1278), city_label, font=fonts["mono_sm"], fill=(212, 202, 188))

    # Double hairline + bottom safe-zone URL pill (inside y <= 1560 for 4:5 grid crop!)
    draw.rectangle([140, 1352, W - 140, 1355], fill=(224, 122, 79))
    draw.rectangle([140, 1361, W - 140, 1363], fill=(120, 108, 94))
    draw_pill(draw, W // 2, 1455, "blackpeopledaily.com", fonts["sans_md"], bg=ELEVATED, fg=IVORY, outline=TERRACOTTA, pad_x=42, pad_y=15)

    canvas.save(out_png, format="PNG", optimize=True)


def upload_to_drive(file_path: Path) -> str:
    out = subprocess.check_output([GDRIVE_BIN, "mutate", "upload", str(file_path)], text=True)
    m = re.search(r"ID:\s*([^)\s]+)", out)
    if not m:
        raise RuntimeError(f"Could not parse Drive file ID from: {out}")
    file_id = m.group(1)
    subprocess.check_call(
        [GDRIVE_BIN, "mutate", "share", file_id, "--type", "anyone", "--role", "reader", "--notify=false"],
        stdout=subprocess.DEVNULL,
    )
    return f"https://drive.google.com/uc?export=download&id={file_id}"


def upload_to_github_release(file_path: Path, repo: str, tag: str = "latest-reel") -> str:
    """Upload MP4 or Cover PNG to a GitHub release asset for public HTTPS fetch by Meta."""
    gh_bin = shutil.which("gh") or "gh"
    view = subprocess.run([gh_bin, "release", "view", tag, "--repo", repo], capture_output=True, text=True)
    if view.returncode != 0:
        subprocess.check_call(
            [
                gh_bin,
                "release",
                "create",
                tag,
                "--repo",
                repo,
                "--title",
                "Latest News Reel Assets",
                "--notes",
                "Temporary hosting for Instagram Reels publishing",
            ]
        )
    # Copy to a fixed rolling filename so the latest-reel release always has
    # only 2 assets and never hits GitHub's 1,000-asset-per-release limit.
    rolling_name = (
        "bpd_news_reel_latest.mp4"
        if file_path.suffix.lower() == ".mp4"
        else f"bpd_news_reel_cover_latest{file_path.suffix.lower()}"
    )
    rolling_path = file_path.with_name(rolling_name)
    shutil.copy2(file_path, rolling_path)
    subprocess.check_call([gh_bin, "release", "upload", tag, str(rolling_path), "--repo", repo, "--clobber"])
    return f"https://github.com/{repo}/releases/download/{tag}/{rolling_name}"


def seconds_until_top_of_hour(now: dt.datetime) -> float:
    """Return seconds until next :00 when minute >= 30; return 0 if run started late."""
    if now.minute < 30:
        return 0.0
    target = (now + dt.timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
    return max(0.0, (target - now).total_seconds())


def publish_reel_to_instagram(
    video_url: str,
    cover_url: str,
    caption: str,
    publish_on_the_hour: bool = False,
) -> str:
    token = os.environ.get("META_IG_ACCESS_TOKEN", "").strip()
    if not token:
        token = subprocess.check_output(
            [FIREBASE_BIN, "apphosting:secrets:access", "META_IG_ACCESS_TOKEN", "--project", "black-people-daily", "--non-interactive"],
            text=True,
        ).strip()
    if not token:
        raise RuntimeError("Empty META_IG_ACCESS_TOKEN from env or Secret Manager.")

    create_req = urllib.request.Request(
        f"https://graph.facebook.com/v21.0/{IG_USER_ID}/media",
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        data=urllib.parse.urlencode(
            {
                "media_type": "REELS",
                "video_url": video_url,
                "cover_url": cover_url,
                "share_to_feed": "true",
                "caption": caption,
                "access_token": token,
            }
        ).encode("utf-8"),
    )
    try:
        with urllib.request.urlopen(create_req, timeout=30) as resp:
            creation_id = json.loads(resp.read().decode("utf-8"))["id"]
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"Meta Reel creation HTTP {err.code}: {detail}")

    # Wait up to 120s for Meta to finish ingesting the Reel MP4
    for _ in range(24):
        time.sleep(5)
        status_url = f"https://graph.facebook.com/v21.0/{creation_id}?fields=status_code,status&access_token={urllib.parse.quote(token)}"
        with urllib.request.urlopen(status_url, timeout=20) as resp:
            info = json.loads(resp.read().decode("utf-8"))
        status = info.get("status_code")
        if status == "FINISHED":
            break
        if status == "ERROR":
            raise RuntimeError(f"Meta Reels processing failed for container {creation_id}: {info}")

    if publish_on_the_hour:
        now = dt.datetime.now(dt.timezone.utc)
        wait_s = seconds_until_top_of_hour(now)
        if wait_s > 0:
            target = (now + dt.timedelta(hours=1)).replace(minute=0, second=0, microsecond=0)
            print(f"Waiting {int(wait_s)}s to publish exactly at {target.isoformat()}", file=sys.stderr)
            time.sleep(wait_s)
        else:
            print("Run started late; publishing immediately.", file=sys.stderr)

    pub_req = urllib.request.Request(
        f"https://graph.facebook.com/v21.0/{IG_USER_ID}/media_publish",
        method="POST",
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        data=urllib.parse.urlencode({"creation_id": creation_id, "access_token": token}).encode("utf-8"),
    )
    try:
        with urllib.request.urlopen(pub_req, timeout=30) as resp:
            return json.loads(resp.read().decode("utf-8"))["id"]
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"Meta Reel publish HTTP {err.code}: {detail}")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--publish", action="store_true", help="Upload MP4 & Cover PNG and publish Reel live to Instagram")
    parser.add_argument("--seed", type=int, default=None, help="Optional RNG seed for still shuffling")
    parser.add_argument("--silent", action="store_true", help="Skip background audio and output silent MP4")
    parser.add_argument(
        "--host",
        choices=["auto", "gdrive", "github-release"],
        default="auto",
        help="Where to host temporary MP4/Cover URLs for Instagram Graph API ingest",
    )
    parser.add_argument(
        "--publish-on-the-hour",
        action="store_true",
        help="After Meta finishes processing, wait until the next top of the hour before media_publish",
    )
    args = parser.parse_args()

    try:
        stories = fetch_four_stories()
    except RuntimeError:
        print(json.dumps({"ok": True, "published": False, "skipped": "not enough fresh stories"}))
        return
    if len(stories) < 4:
        print(json.dumps({"ok": True, "published": False, "skipped": "not enough fresh stories"}))
        return

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    rng = random.Random(args.seed)
    rng.shuffle(manifest)
    stills = [prepare_still(item) for item in manifest[:5]]
    REELS_DIR.mkdir(parents=True, exist_ok=True)
    stamp = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    out_mp4 = REELS_DIR / f"bpd_news_reel_{stamp}.mp4"
    out_cover = REELS_DIR / f"bpd_news_reel_{stamp}_cover.png"

    audio_path = None if args.silent else pick_random_audio(rng)
    if audio_path:
        silent_mp4 = REELS_DIR / f"bpd_news_reel_{stamp}_silent.mp4"
        render_news_reel(stories, stills, silent_mp4)
        attach_audio_track(silent_mp4, audio_path, out_mp4)
        silent_mp4.unlink(missing_ok=True)
    else:
        render_news_reel(stories, stills, out_mp4)

    render_reel_cover(stories, stills[0], out_cover)
    caption = build_reel_caption(stories)

    ig_media_id = None
    if args.publish:
        gh_repo = os.environ.get("GITHUB_REPOSITORY", "").strip()
        use_gh_release = args.host == "github-release" or (args.host == "auto" and bool(gh_repo))
        if use_gh_release:
            repo = gh_repo or "TheStukesCompany/bpd-news-reels"
            video_url = upload_to_github_release(out_mp4, repo)
            cover_url = upload_to_github_release(out_cover, repo)
        else:
            video_url = upload_to_drive(out_mp4)
            cover_url = upload_to_drive(out_cover)
        ig_media_id = publish_reel_to_instagram(
            video_url,
            cover_url,
            caption,
            publish_on_the_hour=args.publish_on_the_hour,
        )
        save_history(stories, ig_media_id)

    print(
        json.dumps(
            {
                "ok": True,
                "published": bool(ig_media_id),
                "igMediaId": ig_media_id,
                "mp4": str(out_mp4),
                "coverPng": str(out_cover),
                "audioTrack": audio_path.name if audio_path else None,
                "stillsUsed": [f"{s['city']} ({s['filename']})" for s in stills[:4]],
                "stories": [{"region": s["region"], "publisher": s["publisherName"], "title": strip_em_dashes(s["title"])} for s in stories],
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
