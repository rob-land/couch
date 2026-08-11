#!/usr/bin/env python3
"""Fake Jellyfin server for couch/zoetrope UI QA.

Serves the endpoint subset suite_providers.aio.jellyfin actually hits,
with a synthetic library whose titles are chosen to stress the UI
(very long titles, medium, short) and generated poster art.
"""
import io
import json
import os
import re
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import urlparse, parse_qs

from PIL import Image, ImageDraw, ImageFont

PORT = 8811
TICK = 10_000_000  # ticks per second

MOVIE_TITLES = [
    "The Extraordinarily Long Motion Picture Title That Never Truly Ends: Part II",
    "Up",
    "A Considerably Wordy Adventure Across the Seven Mountain Ranges of Northern Wherever",
    "Heat",
    "The Documentary About Documentaries (Director's Extended Anniversary Cut)",
    "Arrival of the Unpronounceable: Qxyzzyphth's Revenge",
    "Big",
    "Midnight Train to the Very Distant Suburbs of the Metropolitan Area",
    "Jaws",
    "An Inconveniently Comprehensive History of Absolutely Everything Ever",
    "Ran",
    "The Second-Longest Title in This Entire Synthetic Test Library of Ours",
    "Alien",
    "Whispered Conversations Overheard in the Corridors of Power and Elsewhere",
    "Duel",
    "The Punctuation Test: Colons, Semicolons; Dashes — and (Parentheses)",
    "Klute",
    "Seventeen Increasingly Improbable Ways to Leave Your Hometown Forever",
    "Tron",
    "The Absolutely Final Film in the Franchise, We Promise This Time: Finale",
    "M",
    "Return of the Extremely Long Subtitle: A Study in Ellipsization Behavior",
    "Rope",
    "Councils of the Elder Wyrms and the Long Winter of the Fourth Age, Book One",
]

SHOW_TITLES = [
    "The Streaming Wars: A Limited Series About Unlimited Series",
    "Ted",
    "Chronicles of the Interminable Committee Meeting, Season-Long Edition",
    "Veep",
    "Detectives Who Solve Crimes by Standing in the Rain Looking Pensive",
    "Fargo",
    "The Great International Baking Program of Considerable Renown",
    "Dark",
    "Astronauts Arguing About Sandwiches: The Complete Oral History",
    "Loot",
    "One Hundred and One Ways to Misplace a Perfectly Good Spaceship",
    "Mums",
]


def _movie(i, title):
    return {
        "Id": f"m{i}",
        "Name": title,
        "Type": "Movie",
        "Overview": f"Synthetic overview for test movie {i}.",
        "ProductionYear": 1980 + i,
        "RunTimeTicks": (4800 + 240 * i) * TICK,
        "OfficialRating": "PG-13",
        "ImageTags": {"Primary": "pp"},
        "BackdropImageTags": ["bb"],
        "ProviderIds": {},
        "UserData": {},
    }


def _show(i, title):
    return {
        "Id": f"s{i}",
        "Name": title,
        "Type": "Series",
        "Overview": f"Synthetic overview for test show {i}.",
        "ProductionYear": 2000 + i,
        "OfficialRating": "TV-PG",
        "ImageTags": {"Primary": "pp"},
        "BackdropImageTags": ["bb"],
        "ProviderIds": {},
        "UserData": {},
    }


MOVIES = [_movie(i, t) for i, t in enumerate(MOVIE_TITLES)]
SHOWS = [_show(i, t) for i, t in enumerate(SHOW_TITLES)]
BY_ID = {it["Id"]: it for it in MOVIES + SHOWS}

# Resume rail: first 10 movies, partially played.
RESUME = []
for k, m in enumerate(MOVIES[:10]):
    r = dict(m)
    dur_s = m["RunTimeTicks"] // TICK
    frac = 0.15 + 0.08 * k
    r["UserData"] = {
        "PlaybackPositionTicks": int(m["RunTimeTicks"] * frac),
        "PlayedPercentage": round(frac * 100, 1),
        "LastPlayedDate": f"2026-07-{20 + (k % 9):02d}T21:00:00Z",
    }
    RESUME.append(r)

_FONTS = [
    "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/dejavu-sans-fonts/DejaVuSans.ttf",
]


def _font(size):
    for p in _FONTS:
        try:
            return ImageFont.truetype(p, size)
        except OSError:
            continue
    return ImageFont.load_default()


def _poster(item, landscape=False):
    idx = int(re.sub(r"\D", "", item["Id"]) or 0)
    w, h = (780, 440) if landscape else (400, 600)
    hue = (idx * 47) % 360
    img = Image.new("HSV", (w, h), (int(hue / 360 * 255), 180, 150)).convert("RGB")
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, w - 1, h - 1], outline=(255, 255, 255), width=6)
    d.text((w // 2, h // 3), item["Id"].upper(), font=_font(120),
           fill=(255, 255, 255), anchor="mm")
    # Full title near the bottom so art never substitutes for UI labels.
    words, lines, cur = item["Name"].split(), [], ""
    for wd in words:
        if len(cur) + len(wd) < 26:
            cur = f"{cur} {wd}".strip()
        else:
            lines.append(cur)
            cur = wd
    lines.append(cur)
    y = h - 30 - 26 * len(lines[:5])
    for ln in lines[:5]:
        d.text((w // 2, y), ln, font=_font(22), fill=(255, 255, 255),
               anchor="mm")
        y += 26
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=70)
    return buf.getvalue()


class Handler(BaseHTTPRequestHandler):
    def log_message(self, fmt, *args):
        print(f"[fakejf] {self.path.split('?')[0]}")

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _jpeg(self, data):
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self):
        self._json({}, 200)

    def do_GET(self):
        # FAKEJF_FAIL=auth -> reject every credential, like a revoked
        # Jellyfin token (field report 2026-08-08).
        if os.environ.get("FAKEJF_FAIL") == "auth":
            self.send_response(401)
            self.send_header("Content-Length", "0")
            self.end_headers()
            return
        u = urlparse(self.path)
        q = parse_qs(u.query)
        path = u.path

        m = re.match(r"^/Items/([^/]+)/Images/(\w+)", path)
        if m:
            item = BY_ID.get(m.group(1))
            if item is None:
                self._json({}, 404)
                return
            self._jpeg(_poster(item, landscape=(m.group(2) != "Primary")))
            return

        if path.endswith("/Items/Resume"):
            self._json({"Items": RESUME,
                        "TotalRecordCount": len(RESUME)})
            return
        if path.endswith("/Items/Latest"):
            # FAKEJF_FAIL=latest -> one rail errors while others load,
            # reproducing "error banner + populated rails".
            if os.environ.get("FAKEJF_FAIL") == "latest":
                self.send_response(500)
                self.send_header("Content-Length", "0")
                self.end_headers()
                return
            latest = MOVIES[10:22] + SHOWS[:6]
            self._json(latest)   # /Latest returns a flat list
            return
        if path == "/Shows/NextUp":
            self._json({"Items": []})
            return
        if re.match(r"^/Users/[^/]+/Items$", path):
            types = (q.get("IncludeItemTypes", [""])[0]).split(",")
            out = []
            if "Movie" in types:
                out += MOVIES
            if "Series" in types:
                out += SHOWS
            limit = int(q.get("Limit", ["60"])[0])
            self._json({"Items": out[:limit],
                        "TotalRecordCount": len(out)})
            return
        if re.match(r"^/Users/[^/]+$", path):
            self._json({"Id": "u1", "Name": "Rob"})
            return
        self._json({"Items": []})


if __name__ == "__main__":
    print(f"[fakejf] serving on 127.0.0.1:{PORT}")
    ThreadingHTTPServer(("127.0.0.1", PORT), Handler).serve_forever()
