import os
import re
import json
import time
import math
import base64
import hashlib
import random
import subprocess
import urllib.error
import urllib.request
import urllib.parse
from pathlib import Path

# ==================================================
# 1. PENGATURAN THUMBNAIL (1280x720)
# ==================================================

OUTPUT = Path("output")
VISUAL_DIR = OUTPUT / "visuals"
CACHE_DIR = Path("cache/thumbnails")

OUTPUT.mkdir(parents=True, exist_ok=True)
CACHE_DIR.mkdir(parents=True, exist_ok=True)

SCRIPT_PATH = OUTPUT / "script.json"
THUMB_PATH = OUTPUT / "thumbnail.jpg"

WIDTH = 1280
HEIGHT = 720

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_BASE = os.getenv(
    "GEMINI_BASE",
    "https://generativelanguage.googleapis.com/v1beta"
).rstrip("/")
GEMINI_IMAGE_MODEL = os.getenv(
    "GEMINI_IMAGE_MODEL",
    "gemini-2.5-flash-image"
).strip()

POLLINATIONS_BASE = os.getenv(
    "POLLINATIONS_BASE",
    "https://image.pollinations.ai/prompt"
).rstrip("/")
AI_IMAGE_PROVIDER = os.getenv("AI_IMAGE_PROVIDER", "auto").lower().strip()

FONT_FILE = os.getenv(
    "THUMB_FONT_FILE",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
).strip()
ENABLE_THUMB_TEXT = os.getenv("ENABLE_THUMB_TEXT", "true").lower().strip() in ("1", "true", "yes")


# ==================================================
# 2. BACA SCRIPT.JSON
# ==================================================

if not SCRIPT_PATH.exists():
    raise FileNotFoundError("File output/script.json tidak ditemukan.")

script_data = json.loads(SCRIPT_PATH.read_text(encoding="utf-8"))
title = re.sub(r"\s+", " ", str(script_data.get("title", "Cerita Fiksi")).strip())
tone = str(script_data.get("tone", "")).strip()
thumb_prompt = re.sub(
    r"\s+",
    " ",
    str(
        script_data.get("thumbnail_prompt")
        or f"{title}, atmospheric fiction story scene, dramatic lighting, no text, no watermark"
    ).strip()
)


def verify_image(path: Path):
    subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "stream=codec_type,width,height",
            "-of", "json",
            str(path)
        ],
        capture_output=True,
        check=True
    )


def fetch_bytes(url: str, headers=None, data=None, timeout=150) -> bytes | None:
    req_headers = {"User-Agent": "YouTubeLongFictionThumbnail/1.0"}
    if headers:
        req_headers.update(headers)
    for attempt in range(3):
        try:
            req = urllib.request.Request(url, data=data, headers=req_headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504) and attempt < 2:
                time.sleep(5 * (attempt + 1))
                continue
            return None
        except Exception:
            if attempt < 2:
                time.sleep(3 * (attempt + 1))
                continue
            return None
    return None


def generate_thumb_base() -> Path:
    base_img = OUTPUT / "thumb_base.jpg"
    style_note = f"cinematic widescreen 16:9 fiction cover art, mood: {tone}, no text, no logo" if tone else "cinematic widescreen 16:9 fiction cover art, dramatic lighting, no text, no logo"
    full_prompt = f"{thumb_prompt}, {style_note}"
    cache_file = CACHE_DIR / (hashlib.sha1(full_prompt.encode("utf-8")).hexdigest()[:20] + ".jpg")

    if cache_file.exists():
        try:
            verify_image(cache_file)
            base_img.write_bytes(cache_file.read_bytes())
            return base_img
        except Exception:
            cache_file.unlink(missing_ok=True)

    # 1. Coba Gemini Image bila tersedia
    if AI_IMAGE_PROVIDER in ("auto", "gemini") and GEMINI_API_KEY:
        payload = {
            "contents": [{
                "parts": [{"text": f"Create a horizontal 16:9 thumbnail illustration: {full_prompt}"}]
            }]
        }
        raw = fetch_bytes(
            f"{GEMINI_BASE}/models/{GEMINI_IMAGE_MODEL}:generateContent",
            headers={
                "Content-Type": "application/json",
                "x-goog-api-key": GEMINI_API_KEY
            },
            data=json.dumps(payload).encode("utf-8"),
            timeout=180
        )
        if raw:
            try:
                parsed = json.loads(raw.decode("utf-8"))
                for cand in parsed.get("candidates", []):
                    for part in cand.get("content", {}).get("parts", []):
                        inline = part.get("inlineData") or part.get("inline_data")
                        if inline and inline.get("data"):
                            img_bytes = base64.b64decode(inline["data"])
                            if len(img_bytes) > 5000:
                                cache_file.write_bytes(img_bytes)
                                verify_image(cache_file)
                                base_img.write_bytes(img_bytes)
                                return base_img
            except Exception:
                pass

    # 2. Coba Pollinations bila diizinkan
    if AI_IMAGE_PROVIDER in ("auto", "pollinations"):
        seed = random.randint(1, 999999)
        url = (
            f"{POLLINATIONS_BASE}/{urllib.parse.quote(full_prompt[:450])}?"
            + urllib.parse.urlencode({
                "width": WIDTH,
                "height": HEIGHT,
                "model": "flux",
                "nologo": "true",
                "seed": seed
            })
        )
        img_bytes = fetch_bytes(url, timeout=150)
        if img_bytes and len(img_bytes) > 5000:
            try:
                cache_file.write_bytes(img_bytes)
                verify_image(cache_file)
                base_img.write_bytes(img_bytes)
                return base_img
            except Exception:
                cache_file.unlink(missing_ok=True)

    # 3. Fallback ke visual adegan pertama yang sudah di-render
    if VISUAL_DIR.exists():
        existing = sorted(VISUAL_DIR.glob("scene_*.*"))
        for candidate in existing:
            try:
                verify_image(candidate)
                return candidate
            except Exception:
                continue

    # 4. Fallback terakhir: latar gelap polos
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "lavfi",
            "-i", f"color=c=0x141b2d:s={WIDTH}x{HEIGHT}",
            "-frames:v", "1",
            str(base_img)
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=True
    )
    return base_img


def wrap_thumb_headline(text: str, max_chars: int = 22, max_lines: int = 3) -> list[str]:
    cleaned = re.sub(r"[^\w\s\-?!:.,']", "", text).strip()
    if not cleaned:
        cleaned = "CERITA FIKSI"
    words = cleaned.upper().split()
    lines = []
    cur = ""
    for w in words:
        candidate = (cur + " " + w).strip()
        if len(candidate) <= max_chars:
            cur = candidate
        else:
            if cur:
                lines.append(cur)
            cur = w
            if len(lines) >= max_lines:
                break
    if cur and len(lines) < max_lines:
        lines.append(cur)
    if len(lines) == max_lines and words:
        joined_len = len(" ".join(lines))
        if joined_len < len(" ".join(words)) and len(lines[-1]) > 3:
            lines[-1] = lines[-1][: max(1, max_chars - 1)].rstrip() + "…"
    return lines[:max_lines]


def escape_drawtext(s: str) -> str:
    return (
        s.replace("\\", "\\\\")
        .replace(":", "\\:")
        .replace("'", "\\'")
        .replace("%", "\\%")
    )


src_img = generate_thumb_base()

# Skala + crop ke 1280x720 + gradasi gelap di bagian bawah untuk keterbacaan teks
vf_chain = [
    f"scale={WIDTH}:{HEIGHT}:force_original_aspect_ratio=increase",
    f"crop={WIDTH}:{HEIGHT}",
    "eq=contrast=1.06:saturation=1.08",
    # Vignette / darken lower band
    f"drawbox=x=0:y={int(HEIGHT * 0.56)}:w={WIDTH}:h={int(HEIGHT * 0.44)}:color=black@0.65:t=fill"
]

has_font = bool(FONT_FILE and Path(FONT_FILE).exists())
if ENABLE_THUMB_TEXT and has_font:
    lines = wrap_thumb_headline(title, max_chars=22, max_lines=3)
    line_h = 84
    total_h = line_h * len(lines)
    start_y = HEIGHT - 70 - total_h
    for idx, line in enumerate(lines):
        y_pos = start_y + idx * line_h
        esc_line = escape_drawtext(line)
        vf_chain.append(
            f"drawtext=fontfile='{escape_drawtext(FONT_FILE)}':"
            f"text='{esc_line}':"
            f"fontcolor=white:fontsize=68:"
            f"borderw=4:bordercolor=black@0.9:"
            f"shadowx=3:shadowy=3:shadowcolor=black@0.85:"
            f"x=(w-text_w)/2:y={y_pos}"
        )

subprocess.run(
    [
        "ffmpeg", "-y",
        "-i", str(src_img),
        "-vf", ",".join(vf_chain),
        "-q:v", "2",
        str(THUMB_PATH)
    ],
    check=True
)

if not THUMB_PATH.exists() or THUMB_PATH.stat().st_size < 2000:
    raise RuntimeError("Gagal membuat thumbnail video panjang.")

print("THUMBNAIL BERHASIL DIBUAT:", THUMB_PATH)
