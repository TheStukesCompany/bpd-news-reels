#!/usr/bin/env python3
"""
Black People Daily — Free Non-Licensed Location Stills Fetcher
Queries Wikimedia Commons strictly for Public Domain / CC0 photographs of cities
across Black People Daily's 7 diaspora regions, verifies license & resolution,
and writes location_stills/manifest.json.
"""

import json
import os
import time
import urllib.parse
import urllib.request
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
OUT_DIR = BASE_DIR / "location_stills"
MANIFEST_PATH = OUT_DIR / "manifest.json"
USER_AGENT = "BlackPeopleDailyMotionBot/1.0 (https://blackpeopledaily.com)"

LOCATIONS = [
    {"city": "Lagos", "region": "Africa", "queries": ["Lagos Island skyline", "Lekki-Ikoyi link bridge"]},
    {"city": "Nairobi", "region": "Africa", "queries": ["Nairobi skyline city", "Nairobi CBD Kenya"]},
    {"city": "Accra", "region": "Africa", "queries": ["Black Star Square Accra", "Independence Arch Accra"]},
    {"city": "Atlanta", "region": "Black America", "queries": ["Atlanta skyline", "Downtown Atlanta Georgia"]},
    {"city": "New York", "region": "Black America", "queries": ["Harlem 125th Street modern", "Manhattan skyline dusk"]},
    {"city": "Kingston", "region": "The Caribbean", "queries": ["Port of Spain skyline", "Bridgetown Barbados waterfront", "Blue Mountains Jamaica"]},
    {"city": "Salvador", "region": "Brazil & South America", "queries": ["Salvador Bahia Elevador Lacerda", "Rio de Janeiro Copacabana skyline"]},
    {"city": "London", "region": "Black Europe", "queries": ["City of London skyline Thames", "Tower Bridge London dusk"]},
    {"city": "Paris", "region": "Black Europe", "queries": ["Paris skyline Eiffel", "Seine Paris sunset"]},
    {"city": "Tokyo", "region": "Asia & Global", "queries": ["Tokyo Station modern", "Shinjuku skyline Tokyo"]},
    {"city": "Melbourne", "region": "African-Australia", "queries": ["Melbourne skyline Yarra River", "Sydney Opera House skyline"]},
]


def is_strict_free_license(meta: dict) -> str | None:
    raw = str((meta.get("LicenseShortName") or {}).get("value") or "").strip()
    lower = raw.lower()
    if any(bad in lower for bad in ("by", "nc", "nd", "sa", "copyright", "fair use", "gfdl")):
        return None
    if lower == "cc0" or lower.startswith("cc0 ") or lower.startswith("public domain") or lower in {"pdm", "cc-pd-mark", "no restrictions"}:
        return raw
    return None


def looks_modern_photo(title: str, w: int, h: int) -> bool:
    tl = title.lower()
    if any(bad in tl for bad in ("map", "engraving", "earthquake", "189", "190", "191", "192", "193", "194", "195", "postcard", "food", "plate", "rice", "flood")):
        return False
    # Avoid panoramic ultra-thin strips or weird squares
    ratio = w / max(h, 1)
    return 0.55 <= ratio <= 2.4


def search_commons(query: str) -> list[dict]:
    params = urllib.parse.urlencode(
        {
            "action": "query",
            "format": "json",
            "generator": "search",
            "gsrnamespace": "6",
            "gsrlimit": "20",
            "gsrsearch": query,
            "prop": "imageinfo",
            "iiprop": "url|size|mime|extmetadata",
            "iiurlwidth": "1920",
        }
    )
    url = f"https://commons.wikimedia.org/w/api.php?{params}"
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=20) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    pages = (data.get("query") or {}).get("pages") or {}
    return list(pages.values())


def main():
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    for old in OUT_DIR.glob("*"):
        if old.is_file():
            old.unlink()
    manifest = []
    seen_urls = set()

    for loc in LOCATIONS:
        city_slug = loc["city"].lower().replace(" ", "_")
        found_for_city = 0

        for query in loc["queries"]:
            if found_for_city >= 2:
                break
            try:
                pages = search_commons(query)
            except Exception as exc:
                print(f"Search warning ({query}): {exc}")
                continue

            for page in pages:
                if found_for_city >= 2:
                    break
                infos = page.get("imageinfo") or []
                if not infos:
                    continue
                info = infos[0]
                mime = info.get("mime", "")
                if mime != "image/jpeg":
                    continue

                w = int(info.get("width") or 0)
                h = int(info.get("height") or 0)
                if w < 1000 or h < 700 or not looks_modern_photo(page.get("title", ""), w, h):
                    continue

                lic = is_strict_free_license(info.get("extmetadata") or {})
                if not lic:
                    continue

                dl_url = info.get("thumburl") or info.get("url")
                if not dl_url or dl_url in seen_urls:
                    continue

                ext = ".png" if mime == "image/png" else ".jpg"
                fname = f"{city_slug}_{found_for_city + 1}{ext}"
                dest = OUT_DIR / fname
                try:
                    req = urllib.request.Request(dl_url, headers={"User-Agent": USER_AGENT})
                    with urllib.request.urlopen(req, timeout=25) as r:
                        blob = r.read()
                    if len(blob) < 40_000:
                        continue
                    dest.write_bytes(blob)
                except Exception as exc:
                    print(f"Download warning ({dl_url}): {exc}")
                    continue

                seen_urls.add(dl_url)
                found_for_city += 1
                manifest.append(
                    {
                        "filename": fname,
                        "city": loc["city"],
                        "region": loc["region"],
                        "license": lic,
                        "width": w,
                        "height": h,
                        "sourceUrl": info.get("descriptionurl") or dl_url,
                    }
                )
                print(f"Saved {fname} | {loc['city']} ({loc['region']}) | {lic} | {w}x{h}")
                time.sleep(0.25)

    MANIFEST_PATH.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps({"ok": True, "totalStills": len(manifest), "manifest": str(MANIFEST_PATH)}))


if __name__ == "__main__":
    main()
