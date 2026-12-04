#!/usr/bin/env python3
"""
Black People Daily — 4 Motion Promo Templates (9:16 Silent MP4, 1080x1920 @ 30fps)
Trained on the 4 YouTube After Effects references:
  01: Urban Opener (NlFOfYqaIwU)         -> Beat-cut punch zoom + diagonal terracotta shutters
  02: Trendy Opener (R4POC5LkTxs)        -> Alternating Day/Night framed photo slides + split UI
  03: 3D Depth Text (2aZaHsVzwZU)        -> Slow push-in over stills + 12-layer extruded 3D type
  04: Kinetic Clean Type (XgwjJXz_A0E)   -> Masked line-by-line reveals + animated hairlines

Always shuffles verified free CC0/Public Domain stills from location_stills/manifest.json
on every execution (unless --seed is passed). Outputs strictly silent (-an) H.264 MP4s.
"""

import argparse
import json
import math
import random
import shutil
import subprocess
from pathlib import Path
from PIL import Image, ImageDraw, ImageEnhance, ImageFont

BASE_DIR = Path(__file__).resolve().parent
STILLS_DIR = BASE_DIR / "location_stills"
MANIFEST_PATH = STILLS_DIR / "manifest.json"
FONTS_DIR = BASE_DIR / "assets" / "fonts"
LOGO_WHITE = BASE_DIR / "assets" / "logos" / "bpd-logo-white-transparent.png"
LOGO_BLACK = BASE_DIR / "assets" / "logos" / "bpd-logo-black-transparent.png"
FFMPEG_BIN = shutil.which("ffmpeg") or "/opt/homebrew/bin/ffmpeg"

W, H = 1080, 1920
FPS = 30
DURATION_SEC = 12
TOTAL_FRAMES = FPS * DURATION_SEC

# Brand Color Tokens (Black People Daily Style Guide)
PARCHMENT = (250, 247, 242)      # #FAF7F2
SURFACE = (255, 255, 255)        # #FFFFFF
SUBTLE = (243, 236, 225)         # #F3ECE1
INK = (22, 19, 16)               # #161310
SECONDARY = (83, 74, 64)         # #534A40
TERRACOTTA = (168, 74, 36)       # #A84A24
BRIGHT_TERRA = (224, 122, 79)    # #E07A4F
EMERALD = (27, 94, 67)           # #1B5E43
GOLD = (229, 181, 90)            # #E5B55A
OBSIDIAN = (14, 12, 10)          # #0E0C0A
ELEVATED = (23, 20, 17)          # #171411
IVORY = (245, 239, 230)          # #F5EFE6
BORDER_STRONG = (200, 187, 166)  # #C8BBA6

BLOCKED_TERMS = ("chrisean", "blueface")


def ease_out_cubic(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 1.0 - (1.0 - t) ** 3


def ease_in_out_cubic(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 4 * t * t * t if t < 0.5 else 1 - ((-2 * t + 2) ** 3) / 2


def lerp(a: float, b: float, t: float) -> float:
    return a + (b - a) * t


def load_fonts() -> dict:
    return {
        "serif_xl": ImageFont.truetype(str(FONTS_DIR / "Fraunces-Bold.ttf"), 92),
        "serif_lg": ImageFont.truetype(str(FONTS_DIR / "Fraunces-Bold.ttf"), 74),
        "serif_md": ImageFont.truetype(str(FONTS_DIR / "Fraunces-Bold.ttf"), 56),
        "cond_xl": ImageFont.truetype(str(FONTS_DIR / "BarlowCondensed-BlackItalic.ttf"), 136),
        "cond_lg": ImageFont.truetype(str(FONTS_DIR / "BarlowCondensed-BlackItalic.ttf"), 104),
        "cond_800": ImageFont.truetype(str(FONTS_DIR / "BarlowCondensed-ExtraBold.ttf"), 84),
        "sans_lg": ImageFont.truetype(str(FONTS_DIR / "PlusJakartaSans-ExtraBold.ttf"), 46),
        "sans_md": ImageFont.truetype(str(FONTS_DIR / "PlusJakartaSans-SemiBold.ttf"), 32),
        "sans_sm": ImageFont.truetype(str(FONTS_DIR / "PlusJakartaSans-SemiBold.ttf"), 24),
        "mono_md": ImageFont.truetype(str(FONTS_DIR / "JetBrainsMono-Bold.ttf"), 24),
        "mono_sm": ImageFont.truetype(str(FONTS_DIR / "JetBrainsMono-Bold.ttf"), 19),
    }


def load_logo(path: Path, width: int) -> Image.Image:
    im = Image.open(path).convert("RGBA")
    ratio = width / im.width
    return im.resize((width, int(im.height * ratio)), Image.Resampling.LANCZOS)


def prepare_still(item: dict) -> dict:
    """Pre-scales each still once to ~2200px max edge for fast bilinear Ken Burns crops."""
    im = Image.open(STILLS_DIR / item["filename"]).convert("RGB")
    max_dim = 2200
    if max(im.size) > max_dim:
        im.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)
    return {**item, "image": im}


def crop_cover(im: Image.Image, target_w: int, target_h: int, zoom: float = 1.0, pan_x: float = 0.5, pan_y: float = 0.5, brightness: float = 1.0, contrast: float = 1.0) -> Image.Image:
    iw, ih = im.size
    target_ratio = target_w / target_h
    img_ratio = iw / ih

    if img_ratio > target_ratio:
        base_ch = ih
        base_cw = ih * target_ratio
    else:
        base_cw = iw
        base_ch = iw / target_ratio

    cw = max(64.0, base_cw / zoom)
    ch = max(64.0, base_ch / zoom)
    x0 = (iw - cw) * max(0.0, min(1.0, pan_x))
    y0 = (ih - ch) * max(0.0, min(1.0, pan_y))

    cropped = im.crop((x0, y0, x0 + cw, y0 + ch)).resize(
        (target_w, target_h), Image.Resampling.BILINEAR
    )
    if brightness != 1.0:
        cropped = ImageEnhance.Brightness(cropped).enhance(brightness)
    if contrast != 1.0:
        cropped = ImageEnhance.Contrast(cropped).enhance(contrast)
    return cropped


def draw_pill(draw: ImageDraw.Draw, cx: int, cy: int, text: str, font, bg, fg, outline=None, pad_x=34, pad_y=14):
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    rw, rh = tw + pad_x * 2, th + pad_y * 2
    box = [cx - rw // 2, cy - rh // 2, cx + rw // 2, cy + rh // 2]
    draw.rounded_rectangle(box, radius=rh // 2, fill=bg, outline=outline, width=2 if outline else 0)
    draw.text((cx - tw // 2 - bbox[0], cy - th // 2 - bbox[1]), text, font=font, fill=fg)


def draw_masked_line(canvas: Image.Image, x: int, y: int, text: str, font, fill, progress: float, anchor_center: bool = False):
    """Slides text upward through an invisible baseline mask clip."""
    p = ease_out_cubic(progress)
    tmp = ImageDraw.Draw(canvas)
    bbox = tmp.textbbox((0, 0), text, font=font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    pad = 16
    strip = Image.new("RGBA", (tw + pad * 2, th + pad * 2), (0, 0, 0, 0))
    sd = ImageDraw.Draw(strip)
    dy = int((1.0 - p) * (th + pad))
    sd.text((pad - bbox[0], pad - bbox[1] + dy), text, font=font, fill=fill + (255,))
    paste_x = (x - tw // 2 - pad) if anchor_center else (x - pad)
    canvas.paste(strip, (paste_x, y - pad), strip)


def draw_outro_slide(canvas: Image.Image, fonts: dict, logo_white: Image.Image, progress: float, bg_rgb=OBSIDIAN):
    draw = ImageDraw.Draw(canvas)
    draw.rectangle([0, 0, W, H], fill=bg_rgb)
    p = ease_out_cubic(progress)
    offset_y = int((1.0 - p) * 60)

    lx = (W - logo_white.width) // 2
    ly = 620 + offset_y
    canvas.paste(logo_white, (lx, ly), logo_white)

    title = "Black People Daily"
    tb = draw.textbbox((0, 0), title, font=fonts["serif_lg"])
    tw = tb[2] - tb[0]
    draw.text(((W - tw) // 2, 875 + offset_y), title, font=fonts["serif_lg"], fill=IVORY)

    sub = "ONE DIASPORA. ONE FEED."
    sb = draw.textbbox((0, 0), sub, font=fonts["mono_md"])
    sw = sb[2] - sb[0]
    draw.text(((W - sw) // 2, 978 + offset_y), sub, font=fonts["mono_md"], fill=GOLD)

    draw_pill(draw, W // 2, 1140 + offset_y, "blackpeopledaily.com", fonts["sans_md"], bg=ELEVATED, fg=IVORY, outline=TERRACOTTA)


def draw_location_badge(draw: ImageDraw.Draw, x: int, y: int, city: str, region: str, fonts: dict):
    label = f"● {city.upper()} · {region.upper()}"
    bbox = draw.textbbox((0, 0), label, font=fonts["mono_sm"])
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    draw.rounded_rectangle([x, y, x + tw + 36, y + th + 24], radius=8, fill=OBSIDIAN, outline=BRIGHT_TERRA, width=2)
    draw.text((x + 18 - bbox[0], y + 12 - bbox[1]), label, font=fonts["mono_sm"], fill=IVORY)


def pipe_ffmpeg(out_path: Path, frame_gen):
    cmd = [
        FFMPEG_BIN, "-y",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{W}x{H}", "-r", str(FPS),
        "-i", "-",
        "-an",
        "-c:v", "libx264", "-preset", "medium", "-crf", "20", "-pix_fmt", "yuv420p",
        "-movflags", "+faststart",
        str(out_path),
    ]
    proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
    for frame in frame_gen():
        proc.stdin.write(frame.tobytes())
    proc.stdin.close()
    rc = proc.wait()
    if rc != 0:
        err = proc.stderr.read().decode("utf-8", errors="ignore")
        raise RuntimeError(f"ffmpeg failed for {out_path.name}: {err}")


# ── Template 01: Urban Opener (NlFOfYqaIwU) ───────────────────────────────────
def render_template_01(stills: list[dict], fonts: dict, logo_w: Image.Image, out_path: Path):
    beats = [
        ("ONE", "DIASPORA", stills[0 % len(stills)]),
        ("SEVEN", "REGIONS", stills[1 % len(stills)]),
        ("64+ LIVE", "NEWSROOMS", stills[2 % len(stills)]),
        ("ZERO", "NOISE", stills[3 % len(stills)]),
        ("HOURLY", "WIRE", stills[4 % len(stills)]),
    ]
    beat_frames = 60  # 2.0s per cut; 5 beats = 10s + 2s outro = 12s

    def frames():
        for f in range(TOTAL_FRAMES):
            if f >= 300:
                canvas = Image.new("RGB", (W, H), OBSIDIAN)
                draw_outro_slide(canvas, fonts, logo_w, (f - 300) / 28.0)
                yield canvas
                continue

            b_idx = f // beat_frames
            lf = f % beat_frames
            lt = lf / beat_frames
            line1, line2, still = beats[b_idx]

            # Zoom-punch into each still
            zoom = lerp(1.26, 1.07, ease_out_cubic(min(1.0, lt * 1.4)))
            pan_x = lerp(0.35, 0.65, lt) if b_idx % 2 == 0 else lerp(0.65, 0.35, lt)
            bg = crop_cover(still["image"], W, H, zoom=zoom, pan_x=pan_x, pan_y=0.48, brightness=0.52, contrast=1.12)

            draw = ImageDraw.Draw(bg)
            # Top & Bottom Obsidian safe-zone scrim bars
            draw.rectangle([0, 0, W, 210], fill=OBSIDIAN)
            draw.rectangle([0, H - 240, W, H], fill=OBSIDIAN)
            draw.text((64, 126), "BLACK PEOPLE DAILY", font=fonts["mono_md"], fill=GOLD)
            draw_location_badge(draw, 64, 1370, still["city"], still["region"], fonts)

            # Kinetic condensed slam + terracotta flash shutter on transition
            slam = ease_out_cubic(min(1.0, lf / 14.0))
            ox = int((1.0 - slam) * (-420 if b_idx % 2 == 0 else 420))
            draw.polygon([(40 + ox, 760), (940 + ox, 760), (910 + ox, 920), (10 + ox, 920)], fill=TERRACOTTA)
            draw.text((74 + ox, 770), line1, font=fonts["cond_xl"], fill=PARCHMENT)

            draw.polygon([(90 - ox, 928), (960 - ox, 928), (930 - ox, 1082), (60 - ox, 1082)], fill=PARCHMENT)
            draw.text((120 - ox, 938), line2, font=fonts["cond_xl"], fill=INK)

            # Diagonal terracotta transition shutter in first 6 frames of beat
            if lf < 7:
                shutter_x = int(lerp(0, W + 400, lf / 7.0))
                draw.polygon([(shutter_x - 380, 0), (shutter_x, 0), (shutter_x - 260, H), (shutter_x - 640, H)], fill=BRIGHT_TERRA)

            draw.text((64, H - 150), "BLACKPEOPLEDAILY.COM", font=fonts["mono_sm"], fill=IVORY)
            yield bg

    pipe_ffmpeg(out_path, frames)


# ── Template 02: Trendy Editorial Split Opener (R4POC5LkTxs) ──────────────────
def render_template_02(stills: list[dict], fonts: dict, logo_w: Image.Image, out_path: Path):
    def frames():
        for f in range(TOTAL_FRAMES):
            scene = f // 90  # 4 scenes x 3s = 12s
            lf = f % 90
            lt = lf / 90.0

            if scene == 0:
                # Day Parchment + top rounded still window sliding down
                canvas = Image.new("RGB", (W, H), PARCHMENT)
                draw = ImageDraw.Draw(canvas)
                still = stills[0 % len(stills)]
                enter = ease_out_cubic(min(1.0, lf / 22.0))
                photo = crop_cover(still["image"], 940, 820, zoom=lerp(1.04, 1.14, lt), pan_x=0.5, pan_y=0.5)
                py = int(lerp(-860, 140, enter))
                canvas.paste(photo, (70, py))
                draw.rectangle([70, py, 1010, py + 820], outline=INK, width=4)

                ty = int(lerp(1500, 1040, enter))
                draw.rectangle([70, ty - 54, 340, ty - 12], fill=EMERALD)
                draw.text((88, ty - 47), "HOURLY BRIEF", font=fonts["mono_sm"], fill=PARCHMENT)
                draw.text((70, ty + 10), "Every Hour.", font=fonts["serif_xl"], fill=INK)
                draw.text((70, ty + 112), "Seven Regions.", font=fonts["serif_xl"], fill=TERRACOTTA)
                draw_location_badge(draw, 70, 1340, still["city"], still["region"], fonts)
                draw_pill(draw, W // 2, H - 155, "blackpeopledaily.com", fonts["sans_sm"], SURFACE, INK, outline=INK)

            elif scene == 1:
                # Night Obsidian + lower split still sliding up
                canvas = Image.new("RGB", (W, H), OBSIDIAN)
                draw = ImageDraw.Draw(canvas)
                still = stills[1 % len(stills)]
                enter = ease_out_cubic(min(1.0, lf / 22.0))
                photo = crop_cover(still["image"], 940, 840, zoom=lerp(1.02, 1.12, lt), pan_x=0.45, pan_y=0.5)
                py = int(lerp(1960, 880, enter))
                canvas.paste(photo, (70, py))
                draw.rectangle([70, py, 1010, py + 840], outline=BRIGHT_TERRA, width=3)

                draw_masked_line(canvas, 70, 220, "VERIFIED", fonts["serif_xl"], IVORY, lf / 20.0)
                draw_masked_line(canvas, 70, 326, "GLOBAL BLACK", fonts["serif_xl"], BRIGHT_TERRA, (lf - 6) / 20.0)
                draw_masked_line(canvas, 70, 432, "JOURNALISM.", fonts["serif_xl"], GOLD, (lf - 12) / 20.0)
                draw_location_badge(draw, 70, 580, still["city"], still["region"], fonts)

            elif scene == 2:
                # Twin parallel still cards sliding in opposite directions
                canvas = Image.new("RGB", (W, H), SUBTLE)
                draw = ImageDraw.Draw(canvas)
                s_a = stills[2 % len(stills)]
                s_b = stills[3 % len(stills)]
                enter = ease_out_cubic(min(1.0, lf / 24.0))

                card_a = crop_cover(s_a["image"], 450, 760, zoom=lerp(1.05, 1.13, lt))
                card_b = crop_cover(s_b["image"], 450, 760, zoom=lerp(1.13, 1.05, lt))
                ax = int(lerp(-500, 70, enter))
                bx = int(lerp(1100, 560, enter))
                canvas.paste(card_a, (ax, 210))
                canvas.paste(card_b, (bx, 330))
                draw_location_badge(draw, ax + 16, 900, s_a["city"], s_a["region"], fonts)
                draw_location_badge(draw, bx + 16, 1020, s_b["city"], s_b["region"], fonts)

                draw.rectangle([70, 1220, 1010, 1460], fill=INK)
                draw_masked_line(canvas, 540, 1265, "ONE FEED.", fonts["serif_lg"], PARCHMENT, lf / 22.0, anchor_center=True)
                draw_masked_line(canvas, 540, 1355, "ZERO ALGORITHMIC NOISE.", fonts["mono_md"], GOLD, (lf - 8) / 22.0, anchor_center=True)
                draw_pill(draw, W // 2, H - 155, "blackpeopledaily.com", fonts["sans_sm"], PARCHMENT, INK, outline=INK)

            else:
                canvas = Image.new("RGB", (W, H), TERRACOTTA)
                draw_outro_slide(canvas, fonts, logo_w, lf / 28.0, bg_rgb=TERRACOTTA)

            yield canvas

    pipe_ffmpeg(out_path, frames)


# ── Template 03: 3D Extruded Depth Text (2aZaHsVzwZU) ─────────────────────────
def draw_3d_text(draw: ImageDraw.Draw, cx: int, cy: int, text: str, font, depth: int = 14, dx_step: int = -2, dy_step: int = 2, progress: float = 1.0):
    p = ease_out_cubic(progress)
    cur_depth = max(1, int(depth * p))
    bbox = draw.textbbox((0, 0), text, font=font)
    tw, th = bbox[2] - bbox[0], bbox[3] - bbox[1]
    bx = cx - tw // 2 - bbox[0]
    by = cy - th // 2 - bbox[1]

    for layer in range(cur_depth, 0, -1):
        t = layer / max(1, cur_depth)
        r = int(lerp(168, 16, t))
        g = int(lerp(74, 8, t))
        b = int(lerp(36, 5, t))
        draw.text((bx + layer * dx_step, by + layer * dy_step), text, font=font, fill=(r, g, b))

    draw.text((bx, by), text, font=font, fill=PARCHMENT)


def render_template_03(stills: list[dict], fonts: dict, logo_w: Image.Image, out_path: Path):
    acts = [
        ("BLACK PEOPLE", "DAILY", "REAL-TIME GLOBAL WIRE", stills[0 % len(stills)]),
        ("THE SIXTH", "REGION", "DIRECT PUBLISHER LINKS", stills[1 % len(stills)]),
        ("1.7 BILLION", "VOICES", "SEVEN DIASPORA HUBS", stills[2 % len(stills)]),
    ]

    def frames():
        for f in range(TOTAL_FRAMES):
            if f >= 270:
                still = stills[3 % len(stills)]
                bg = crop_cover(still["image"], W, H, zoom=lerp(1.02, 1.1, (f - 270) / 90.0), brightness=0.34, contrast=1.18)
                draw_outro_slide(bg, fonts, logo_w, (f - 270) / 28.0, bg_rgb=OBSIDIAN)
                # Composite softly by drawing semi-transparent backdrop inside outro? No, clean obsidian close matches ref cleanly.
                yield bg
                continue

            act_idx = f // 90
            lf = f % 90
            lt = lf / 90.0
            l1, l2, sub, still = acts[act_idx]

            zoom = lerp(1.00, 1.15, lt)
            bg = crop_cover(still["image"], W, H, zoom=zoom, pan_x=0.5, pan_y=0.45, brightness=0.46, contrast=1.18)
            draw = ImageDraw.Draw(bg)

            # Top & bottom vignettes
            draw.rectangle([0, 0, W, 175], fill=OBSIDIAN)
            draw.rectangle([0, H - 210, W, H], fill=OBSIDIAN)
            draw.text((64, 108), f"● {still['city'].upper()} · {still['region'].upper()}", font=fonts["mono_sm"], fill=GOLD)

            pop = min(1.0, lf / 22.0)
            drift_y = int(math.sin(lt * math.pi) * -14)
            draw_3d_text(draw, W // 2, 820 + drift_y, l1, fonts["cond_lg"], depth=16, dx_step=-2, dy_step=3, progress=pop)
            draw_3d_text(draw, W // 2, 955 + drift_y, l2, fonts["cond_xl"], depth=18, dx_step=-2, dy_step=3, progress=max(0.05, (lf - 6) / 22.0))

            draw.rounded_rectangle([240, 1110, 840, 1170], radius=6, fill=TERRACOTTA)
            sb = draw.textbbox((0, 0), sub, font=fonts["mono_md"])
            draw.text(((W - (sb[2] - sb[0])) // 2, 1126), sub, font=fonts["mono_md"], fill=PARCHMENT)

            draw.text((64, H - 140), "BLACKPEOPLEDAILY.COM", font=fonts["mono_sm"], fill=IVORY)
            yield bg

    pipe_ffmpeg(out_path, frames)


# ── Template 04: Modern Clean Kinetic Typography (XgwjJXz_A0E) ────────────────
def render_template_04(stills: list[dict], fonts: dict, logo_w: Image.Image, out_path: Path):
    def frames():
        for f in range(TOTAL_FRAMES):
            beat = f // 90
            lf = f % 90
            lt = lf / 90.0

            if beat == 0:
                canvas = Image.new("RGB", (W, H), PARCHMENT)
                draw = ImageDraw.Draw(canvas)
                still = stills[0 % len(stills)]

                # Expanding editorial double hairline
                rule_w = int(ease_out_cubic(min(1.0, lf / 20.0)) * 952)
                draw.rectangle([64, 240, 64 + rule_w, 244], fill=INK)
                draw.rectangle([64, 250, 64 + rule_w, 252], fill=BORDER_STRONG)

                draw_masked_line(canvas, 64, 320, "One Diaspora.", fonts["serif_xl"], INK, lf / 20.0)
                draw_masked_line(canvas, 64, 430, "One Feed.", fonts["serif_xl"], TERRACOTTA, (lf - 7) / 20.0)

                inset = crop_cover(still["image"], 952, 760, zoom=lerp(1.02, 1.12, lt))
                canvas.paste(inset, (64, 640))
                draw.rectangle([64, 640, 1016, 1400], outline=INK, width=2)
                draw_location_badge(draw, 84, 1320, still["city"], still["region"], fonts)
                draw_pill(draw, W // 2, H - 155, "blackpeopledaily.com", fonts["sans_sm"], SURFACE, INK, outline=INK)

            elif beat == 1:
                canvas = Image.new("RGB", (W, H), OBSIDIAN)
                draw = ImageDraw.Draw(canvas)
                still = stills[1 % len(stills)]

                # Vertical inset architectural photo strip on right + masked kinetic typography on left
                col = crop_cover(still["image"], 440, 1180, zoom=lerp(1.04, 1.16, lt), pan_y=lerp(0.3, 0.7, lt))
                canvas.paste(col, (576, 300))
                draw.rectangle([576, 300, 1016, 1480], outline=BRIGHT_TERRA, width=2)

                draw.rectangle([64, 420, 260, 464], fill=EMERALD)
                draw.text((84, 428), "● VERIFIED", font=fonts["mono_sm"], fill=PARCHMENT)

                draw_masked_line(canvas, 64, 520, "Seven", fonts["serif_lg"], IVORY, lf / 18.0)
                draw_masked_line(canvas, 64, 610, "Regions.", fonts["serif_lg"], BRIGHT_TERRA, (lf - 5) / 18.0)
                draw_masked_line(canvas, 64, 740, "Ten", fonts["serif_lg"], IVORY, (lf - 10) / 18.0)
                draw_masked_line(canvas, 64, 830, "Languages.", fonts["serif_lg"], GOLD, (lf - 15) / 18.0)
                draw_masked_line(canvas, 64, 960, "Every Hour.", fonts["serif_lg"], IVORY, (lf - 20) / 18.0)
                draw_location_badge(draw, 594, 1400, still["city"], still["region"], fonts)

            elif beat == 2:
                canvas = Image.new("RGB", (W, H), PARCHMENT)
                draw = ImageDraw.Draw(canvas)
                still = stills[2 % len(stills)]

                draw.text((64, 240), "VERIFIED GLOBAL WIRE", font=fonts["mono_md"], fill=TERRACOTTA)
                draw_masked_line(canvas, 64, 300, "64+", fonts["cond_xl"], INK, lf / 20.0)
                draw.rectangle([64, 470, 620, 540], fill=TERRACOTTA)
                draw.text((84, 484), "DIASPORA & HBCU NEWSROOMS", font=fonts["mono_md"], fill=PARCHMENT)

                rule_w = int(ease_out_cubic(min(1.0, lf / 22.0)) * 952)
                draw.rectangle([64, 588, 64 + rule_w, 592], fill=INK)

                inset = crop_cover(still["image"], 952, 820, zoom=lerp(1.05, 1.15, lt))
                canvas.paste(inset, (64, 640))
                draw.rectangle([64, 640, 1016, 1460], outline=INK, width=2)
                draw_location_badge(draw, 84, 1380, still["city"], still["region"], fonts)
                draw_pill(draw, W // 2, H - 155, "blackpeopledaily.com", fonts["sans_sm"], SURFACE, INK, outline=INK)

            else:
                canvas = Image.new("RGB", (W, H), OBSIDIAN)
                draw_outro_slide(canvas, fonts, logo_w, lf / 28.0, bg_rgb=OBSIDIAN)

            yield canvas

    pipe_ffmpeg(out_path, frames)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=None, help="Optional RNG seed (random every run by default)")
    args = parser.parse_args()

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    if len(manifest) < 5:
        raise RuntimeError(f"Expected >= 5 verified stills in {MANIFEST_PATH}, found {len(manifest)}")

    rng = random.Random(args.seed)
    fonts = load_fonts()
    logo_w = load_logo(LOGO_WHITE, 260)
    preloaded = [prepare_still(item) for item in manifest]

    # Assert editorial invariants
    meta_blob = json.dumps(manifest).lower()
    if any(b in meta_blob for b in BLOCKED_TERMS) or "\u2014" in meta_blob:
        raise RuntimeError("Editorial invariant violation in manifest.")

    jobs = [
        ("01_urban_opener_9x16.mp4", render_template_01),
        ("02_trendy_opener_9x16.mp4", render_template_02),
        ("03_3d_depth_text_9x16.mp4", render_template_03),
        ("04_kinetic_clean_type_9x16.mp4", render_template_04),
    ]

    results = []
    for fname, fn in jobs:
        shuffled = list(preloaded)
        rng.shuffle(shuffled)
        out_path = BASE_DIR / fname
        fn(shuffled, fonts, logo_w, out_path)
        results.append({
            "file": str(out_path),
            "stillsUsed": [f"{s['city']} ({s['filename']})" for s in shuffled[:5]],
        })
        print(f"Rendered {fname} using randomized stills: {[s['filename'] for s in shuffled[:5]]}")

    print(json.dumps({"ok": True, "outputs": results}, indent=2))


if __name__ == "__main__":
    main()
