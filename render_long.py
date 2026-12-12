import os
import re
import json
import math
import time
import shutil
import base64
import hashlib
import random
import subprocess
import urllib.error
import urllib.request
import urllib.parse
from pathlib import Path
from html import unescape


# ==================================================
# 1. PENGATURAN VIDEO PANJANG (16:9)
# ==================================================

OUTPUT = Path("output")
VISUAL_DIR = OUTPUT / "visuals"
SCENE_RENDER_DIR = OUTPUT / "scenes_render"

CACHE_DIR = Path("cache/visuals_long")
SEARCH_CACHE = CACHE_DIR / "search"
IMAGE_CACHE = CACHE_DIR / "images"

OUTPUT.mkdir(parents=True, exist_ok=True)
VISUAL_DIR.mkdir(parents=True, exist_ok=True)
SCENE_RENDER_DIR.mkdir(parents=True, exist_ok=True)
SEARCH_CACHE.mkdir(parents=True, exist_ok=True)
IMAGE_CACHE.mkdir(parents=True, exist_ok=True)

WIDTH = int(os.getenv("VIDEO_WIDTH", "1920"))
HEIGHT = int(os.getenv("VIDEO_HEIGHT", "1080"))
FPS = int(os.getenv("VIDEO_FPS", "30"))

MAX_IMAGES = int(os.getenv("MAX_IMAGES", "16"))
MIN_IMAGES = int(os.getenv("MIN_IMAGES", "4"))

X264_PRESET = os.getenv("X264_PRESET", "fast").strip()
X264_CRF = os.getenv("X264_CRF", "19").strip()

# Transisi crossfade antar adegan (detik)
XFADE_DURATION = float(os.getenv("XFADE_DURATION", "0.5"))

# Musik latar opsional (file lokal di repo, misal assets/bgm.mp3)
BGM_FILE = os.getenv("BGM_FILE", "assets/bgm.mp3").strip()
BGM_VOLUME = float(os.getenv("BGM_VOLUME", "0.08"))

# Sumber gambar & AI
API_URL = "https://commons.wikimedia.org/w/api.php"
USER_AGENT = os.getenv(
    "WM_USER_AGENT",
    "YouTubeLongFictionRenderer/1.0 "
    "(https://github.com/abimatahafiz132/youtube-automation; "
    "contact@example.com)"
)

PEXELS_API_KEY = os.getenv("PEXELS_API_KEY", "").strip()
PIXABAY_API_KEY = os.getenv("PIXABAY_API_KEY", "").strip()

MIN_INTERVAL = float(os.getenv("MIN_INTERVAL", "2.5"))
MAX_RETRIES = 5
COMMONS_MAX_FAILS = 3

# Visual AI: auto | gemini | pollinations | none
AI_IMAGE_PROVIDER = os.getenv("AI_IMAGE_PROVIDER", "auto").lower().strip()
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
POLLINATIONS_INTERVAL = float(os.getenv("POLLINATIONS_INTERVAL", "16"))
AI_MAX_FAILS = 2

FICTION_IMAGE_STYLE = (
    "cinematic fiction illustration, atmospheric lighting, rich depth, "
    "widescreen 16:9 composition, detailed environment, no text, no watermark, no logo"
)

ZOOM_MAX = 1.18

# Subtitle (opsional untuk video panjang; aktifkan dengan ENABLE_SUBTITLES=true)
ENABLE_SUBTITLES = os.getenv("ENABLE_SUBTITLES", "true").lower().strip() in ("1", "true", "yes")
SUBTITLE_MAX_WORDS = int(os.getenv("SUBTITLE_MAX_WORDS", "7"))
FONT_NAME = os.getenv("SUBTITLE_FONT", "DejaVu Sans").strip()
FONT_SIZE = int(os.getenv("SUBTITLE_SIZE", "42"))
SUB_MARGIN_V = int(os.getenv("SUBTITLE_MARGIN_V", "80"))
SUB_MARGIN_SIDE = int(os.getenv("SUBTITLE_MARGIN_SIDE", "120"))


# ==================================================
# 2. CEK FFMPEG & FFPROBE
# ==================================================

def check_binaries():
    for prog in ("ffmpeg", "ffprobe"):
        try:
            subprocess.run(
                [prog, "-version"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=True
            )
        except Exception:
            raise RuntimeError(f"{prog} belum terpasang.")


check_binaries()
print("FFmpeg & FFprobe siap.")


# ==================================================
# 3. BACA NASKAH & AUDIO
# ==================================================

script_path = OUTPUT / "script.json"
if not script_path.exists():
    raise FileNotFoundError("File output/script.json tidak ditemukan.")

script_data = json.loads(script_path.read_text(encoding="utf-8"))
title = str(script_data.get("title", "Cerita Fiksi")).strip()
tone = str(script_data.get("tone", "")).strip()

audio_path = OUTPUT / "narration.mp3"
if not audio_path.exists():
    raise FileNotFoundError(
        "File output/narration.mp3 tidak ditemukan. Jalankan generate_long_audio.py terlebih dahulu."
    )

meta_path = OUTPUT / "audio_meta.json"
audio_meta = {}
if meta_path.exists():
    try:
        audio_meta = json.loads(meta_path.read_text(encoding="utf-8"))
    except Exception:
        audio_meta = {}


def get_duration(file_path: Path) -> float:
    res = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(file_path)
        ],
        capture_output=True,
        text=True,
        check=True
    )
    return float(res.stdout.strip())


total_duration = get_duration(audio_path)
if total_duration <= 1.0:
    raise RuntimeError("Durasi audio narasi tidak valid.")

raw_scenes = script_data.get("scenes", [])
scenes = []

if isinstance(raw_scenes, list) and raw_scenes:
    for idx, sc in enumerate(raw_scenes, start=1):
        if isinstance(sc, dict):
            nar = re.sub(r"\s+", " ", str(sc.get("narration", "")).strip())
            vq = re.sub(r"\s+", " ", str(sc.get("visual_query", "")).strip())
            chap = re.sub(r"\s+", " ", str(sc.get("chapter_title", f"Bagian {idx}")).strip())
            if nar or vq:
                scenes.append({
                    "scene": idx,
                    "chapter_title": chap,
                    "narration": nar,
                    "visual_query": vq or f"{title} fiction scene {idx}"
                })

full_narration = re.sub(r"\s+", " ", str(script_data.get("narration", "")).strip())
if not full_narration and scenes:
    full_narration = " ".join(s["narration"] for s in scenes if s["narration"]).strip()

if not scenes:
    sentences = [
        s.strip() for s in re.split(r"(?<=[.!?])\s+", full_narration) if s.strip()
    ]
    if not sentences:
        sentences = [full_narration]
    fallback_queries = [
        str(q).strip() for q in script_data.get("visual_queries", []) if str(q).strip()
    ]
    if not fallback_queries:
        fallback_queries = [f"{title} atmospheric fiction illustration"]
    for idx, sent in enumerate(sentences, start=1):
        scenes.append({
            "scene": idx,
            "chapter_title": f"Bagian {idx}",
            "narration": sent,
            "visual_query": fallback_queries[(idx - 1) % len(fallback_queries)]
        })

scenes = scenes[:MAX_IMAGES]
queries = [s["visual_query"] for s in scenes]

print(f"\nJUDUL        : {title}")
print(f"DURASI AUDIO : {total_duration:.2f} detik ({total_duration / 60:.2f} menit)")
print(f"JUMLAH ADEGAN: {len(scenes)}")


# ==================================================
# 4. FUNGSI HTTP, CACHE & VALIDASI GAMBAR
# ==================================================

_last_request = {}


def throttle(host="default", interval=None):
    if interval is None:
        interval = MIN_INTERVAL
    wait = interval - (time.time() - _last_request.get(host, 0.0))
    if wait > 0:
        time.sleep(wait)
    _last_request[host] = time.time()


def http_fetch(url, headers=None, timeout=60, data=None, interval=None, retries=None):
    req_headers = {"User-Agent": USER_AGENT}
    if headers:
        req_headers.update(headers)

    host = urllib.parse.urlparse(url).netloc
    attempts = retries if retries else MAX_RETRIES

    for attempt in range(attempts):
        throttle(host, interval)
        try:
            req = urllib.request.Request(url, data=data, headers=req_headers)
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return resp.read()
        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504):
                retry_after = e.headers.get("Retry-After", "") if e.headers else ""
                if retry_after.isdigit():
                    delay = min(int(retry_after), 120)
                else:
                    delay = min(90, 5 * (2 ** attempt))
                delay += random.uniform(0, 2)
                print(f"HTTP {e.code} - tunggu {round(delay)} detik ({attempt + 1}/{attempts})")
                time.sleep(delay)
                continue
            return None
        except Exception as e:
            delay = min(60, 3 * (2 ** attempt)) + random.uniform(0, 2)
            print(f"Koneksi gagal: {e} - ulangi dalam {round(delay)} detik")
            time.sleep(delay)
    return None


def get_json(url, headers=None):
    raw = http_fetch(url, headers=headers)
    if raw is None:
        return None
    try:
        return json.loads(raw.decode("utf-8"))
    except Exception:
        return None


def make_key(text: str) -> str:
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:20]


def cache_get(name: str):
    p = SEARCH_CACHE / f"{name}.json"
    if p.exists():
        try:
            return json.loads(p.read_text(encoding="utf-8"))
        except Exception:
            return None
    return None


def cache_set(name: str, value):
    p = SEARCH_CACHE / f"{name}.json"
    p.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")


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


def download_file(url: str, destination: Path) -> bool:
    cached = IMAGE_CACHE / f"{make_key(url)}.img"
    if cached.exists():
        try:
            verify_image(cached)
            shutil.copyfile(cached, destination)
            return True
        except Exception:
            cached.unlink(missing_ok=True)

    content = http_fetch(url, timeout=90)
    if content is None or len(content) < 5000:
        return False

    try:
        cached.write_bytes(content)
        verify_image(cached)
        shutil.copyfile(cached, destination)
        return True
    except Exception:
        cached.unlink(missing_ok=True)
        destination.unlink(missing_ok=True)
        return False


# ==================================================
# 5. SUMBER VISUAL AI & STOK (16:9 LANDSCAPE)
# ==================================================

def clean_text(val) -> str:
    val = unescape(str(val or ""))
    val = re.sub(r"<[^>]+>", "", val)
    val = re.sub(r"\s+", " ", val)
    return val.strip()


def usable_license(metadata: dict) -> bool:
    raw = clean_text(metadata.get("LicenseShortName", {}).get("value", "")).lower()
    raw = raw.replace("creative commons attribution-sharealike", "cc by-sa")
    raw = raw.replace("creative commons attribution", "cc by")
    raw = re.sub(r"\s+", " ", raw)

    if (
        "public domain" in raw
        or raw in ("pd", "cc0")
        or raw.startswith("cc0 ")
        or re.search(r"^cc by(?:-sa)?\s*[1-4](?:\.\d+)?$", raw)
        or "gnu free documentation license" in raw
        or "free art license" in raw
    ):
        return True
    return False


def make_variants(query: str) -> list[str]:
    q = query.strip()
    words = q.split()
    variants = [q]
    if len(words) > 4:
        variants.append(" ".join(words[:4]))
    out = []
    for v in variants:
        if v and v not in out:
            out.append(v)
    return out


commons_fails = 0


def commons_candidates(query: str) -> list[dict]:
    global commons_fails
    cache_name = "commons_" + make_key(query)
    cached = cache_get(cache_name)
    if cached is not None:
        return cached
    if commons_fails >= COMMONS_MAX_FAILS:
        return []

    params = {
        "action": "query",
        "format": "json",
        "generator": "search",
        "gsrsearch": query,
        "gsrnamespace": 6,
        "gsrlimit": 15,
        "prop": "imageinfo",
        "iiprop": "url|mime|extmetadata",
        "iiurlwidth": 1600
    }
    url = API_URL + "?" + urllib.parse.urlencode(params)
    res = get_json(url)
    if res is None:
        commons_fails += 1
        return []

    commons_fails = 0
    pages = list(res.get("query", {}).get("pages", {}).values())
    items = []
    for page in pages:
        info_list = page.get("imageinfo", [])
        if not info_list:
            continue
        info = info_list[0]
        meta = info.get("extmetadata", {})
        if not usable_license(meta):
            continue
        if not info.get("mime", "").startswith("image/"):
            continue
        img_url = info.get("thumburl") or info.get("url")
        if not img_url:
            continue
        title_text = page.get("title", "")
        items.append({
            "url": img_url,
            "file": title_text,
            "author": clean_text(meta.get("Artist", {}).get("value", "Tidak tercantum")),
            "license": clean_text(meta.get("LicenseShortName", {}).get("value", "Tidak diketahui")),
            "source": "https://commons.wikimedia.org/wiki/" + urllib.parse.quote(title_text.replace(" ", "_"))
        })

    cache_set(cache_name, items)
    return items


def pexels_candidates(query: str) -> list[dict]:
    if not PEXELS_API_KEY:
        return []
    cache_name = "pexels_" + make_key(query)
    cached = cache_get(cache_name)
    if cached is not None:
        return cached

    url = "https://api.pexels.com/v1/search?" + urllib.parse.urlencode({
        "query": query,
        "per_page": 8,
        "orientation": "landscape"
    })
    res = get_json(url, {"Authorization": PEXELS_API_KEY})
    if res is None:
        return []

    items = []
    for photo in res.get("photos", []):
        src = photo.get("src", {})
        img_url = src.get("landscape") or src.get("large2x") or src.get("large")
        if img_url:
            items.append({
                "url": img_url,
                "file": "Pexels " + str(photo.get("id", "")),
                "author": photo.get("photographer", "Tidak tercantum"),
                "license": "Pexels License",
                "source": photo.get("url", "")
            })

    cache_set(cache_name, items)
    return items


def pixabay_candidates(query: str) -> list[dict]:
    if not PIXABAY_API_KEY:
        return []
    cache_name = "pixabay_" + make_key(query)
    cached = cache_get(cache_name)
    if cached is not None:
        return cached

    url = "https://pixabay.com/api/?" + urllib.parse.urlencode({
        "key": PIXABAY_API_KEY,
        "q": query,
        "image_type": "photo",
        "orientation": "horizontal",
        "per_page": 8,
        "safesearch": "true"
    })
    res = get_json(url)
    if res is None:
        return []

    items = []
    for hit in res.get("hits", []):
        img_url = hit.get("largeImageURL") or hit.get("webformatURL")
        if img_url:
            items.append({
                "url": img_url,
                "file": "Pixabay " + str(hit.get("id", "")),
                "author": hit.get("user", "Tidak tercantum"),
                "license": "Pixabay License",
                "source": hit.get("pageURL", "")
            })

    cache_set(cache_name, items)
    return items


ai_fails = {"gemini": 0, "pollinations": 0}


def gemini_inline_data(result):
    for cand in (result or {}).get("candidates", []):
        parts = cand.get("content", {}).get("parts", [])
        for part in parts:
            inline = part.get("inlineData") or part.get("inline_data")
            if inline and inline.get("data"):
                mime = inline.get("mimeType") or inline.get("mime_type") or ""
                return base64.b64decode(inline["data"]), mime
    return None, ""


def ai_image_gemini(prompt_text: str, seed: int):
    if not GEMINI_API_KEY:
        return None
    payload = {
        "contents": [{
            "parts": [{
                "text": f"Create a horizontal 16:9 widescreen image: {prompt_text}"
            }]
        }]
    }
    raw = http_fetch(
        f"{GEMINI_BASE}/models/{GEMINI_IMAGE_MODEL}:generateContent",
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": GEMINI_API_KEY
        },
        timeout=180,
        data=json.dumps(payload).encode("utf-8"),
        retries=2
    )
    if raw is None:
        return None
    try:
        res = json.loads(raw.decode("utf-8"))
    except Exception:
        return None
    data_bytes, _ = gemini_inline_data(res)
    return data_bytes


def ai_image_pollinations(prompt_text: str, seed: int):
    url = (
        f"{POLLINATIONS_BASE}/{urllib.parse.quote(prompt_text[:450])}?"
        + urllib.parse.urlencode({
            "width": WIDTH,
            "height": HEIGHT,
            "model": "flux",
            "nologo": "true",
            "seed": seed
        })
    )
    return http_fetch(url, timeout=150, interval=POLLINATIONS_INTERVAL, retries=3)


def ai_image_providers():
    if AI_IMAGE_PROVIDER == "none":
        return []
    if AI_IMAGE_PROVIDER == "gemini":
        return [("gemini", ai_image_gemini)]
    if AI_IMAGE_PROVIDER == "pollinations":
        return [("pollinations", ai_image_pollinations)]

    provs = []
    if GEMINI_API_KEY:
        provs.append(("gemini", ai_image_gemini))
    provs.append(("pollinations", ai_image_pollinations))
    return provs


def generate_ai_image(query: str, destination: Path):
    style_suffix = f"{FICTION_IMAGE_STYLE}, mood: {tone}" if tone else FICTION_IMAGE_STYLE
    prompt_text = f"{query}, {style_suffix}"
    cached = IMAGE_CACHE / f"{make_key('long_ai|' + prompt_text)}.img"

    if cached.exists():
        try:
            verify_image(cached)
            shutil.copyfile(cached, destination)
            return {
                "file": "AI: " + query,
                "author": "AI (cache)",
                "license": "AI-generated",
                "source": "-"
            }
        except Exception:
            cached.unlink(missing_ok=True)

    seed = random.randint(1, 999999)
    for name, fn in ai_image_providers():
        if ai_fails[name] >= AI_MAX_FAILS:
            continue
        print(f"  Membuat gambar AI ({name}) untuk: {query}")
        data_bytes = fn(prompt_text, seed)
        if not data_bytes or len(data_bytes) < 5000:
            ai_fails[name] += 1
            continue
        try:
            cached.write_bytes(data_bytes)
            verify_image(cached)
            shutil.copyfile(cached, destination)
            ai_fails[name] = 0
            return {
                "file": "AI: " + query,
                "author": f"AI ({name})",
                "license": "AI-generated",
                "source": "-"
            }
        except Exception:
            ai_fails[name] += 1
            cached.unlink(missing_ok=True)
            destination.unlink(missing_ok=True)

    return None


PLACEHOLDER_COLORS = [
    "0x16213e", "0x1f1d36", "0x1b3332",
    "0x3a241d", "0x1d2d44", "0x2c1e38"
]


def make_placeholder(destination: Path, idx: int):
    color = PLACEHOLDER_COLORS[idx % len(PLACEHOLDER_COLORS)]
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "lavfi",
            "-i", f"color=c={color}:s={WIDTH}x{HEIGHT}",
            "-frames:v", "1",
            str(destination)
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=True
    )


def collect_visuals() -> list[Path]:
    for old in VISUAL_DIR.iterdir():
        if old.is_file():
            old.unlink()

    images = []
    credits = []
    seen = set()
    stock_sources = [pexels_candidates, pixabay_candidates, commons_candidates]

    for original_query in queries:
        if len(images) >= MAX_IMAGES:
            break

        print(f"\nMencari visual adegan {len(images) + 1}: {original_query}")
        found = False

        if AI_IMAGE_PROVIDER != "none":
            dest = VISUAL_DIR / f"scene_{len(images) + 1:02d}.jpg"
            meta = generate_ai_image(original_query, dest)
            if meta:
                images.append(dest)
                credits.append(meta)
                print(f"  BERHASIL (AI): {dest.name}")
                continue

        for src in stock_sources:
            for q in make_variants(original_query):
                cands = list(src(q))
                if not cands:
                    continue
                random.shuffle(cands)
                for item in cands[:6]:
                    if item["url"] in seen:
                        continue
                    seen.add(item["url"])
                    dest = VISUAL_DIR / f"scene_{len(images) + 1:02d}.jpg"
                    if download_file(item["url"], dest):
                        images.append(dest)
                        credits.append(item)
                        print(f"  BERHASIL ({src.__name__}): {dest.name}")
                        found = True
                        break
                if found:
                    break
            if found:
                break

        if not found:
            print(f"  Visual tidak ditemukan untuk: {original_query}")

    idx = 0
    while len(images) < MIN_IMAGES:
        dest = VISUAL_DIR / f"scene_{len(images) + 1:02d}.jpg"
        make_placeholder(dest, idx)
        images.append(dest)
        idx += 1

    credit_file = OUTPUT / "visual_credits.txt"
    with open(credit_file, "w", encoding="utf-8") as f:
        f.write("KREDIT VISUAL VIDEO PANJANG\n============================\n\n")
        for item in credits:
            f.write(
                f"File   : {item['file']}\n"
                f"Author : {item['author']}\n"
                f"License: {item['license']}\n"
                f"Source : {item['source']}\n\n"
            )

    return images


print("\nMENGUMPULKAN VISUAL...")
images = collect_visuals()
print(f"\nTotal gambar siap render: {len(images)}")


# ==================================================
# 6. DURASI PER ADEGAN & SUBTITLE ASS
# ==================================================

active_scenes = scenes[:len(images)]
while len(active_scenes) < len(images):
    n = len(active_scenes) + 1
    active_scenes.append({
        "scene": n,
        "chapter_title": f"Bagian {n}",
        "narration": "",
        "visual_query": queries[n - 1] if n - 1 < len(queries) else title
    })

# Gunakan durasi dari audio_meta.json jika tersedia, lalu sesuaikan ke total_duration
meta_scenes = audio_meta.get("scenes", []) if isinstance(audio_meta, dict) else []
meta_total = float(audio_meta.get("total_duration", 0.0) or 0.0) if isinstance(audio_meta, dict) else 0.0

scene_durations = []
if len(meta_scenes) == len(active_scenes) and meta_total > 0:
    scale = total_duration / meta_total
    for i, ms in enumerate(meta_scenes):
        dur = float(ms.get("duration", 0.0) or 0.0) * scale
        # Tambahkan porsi jeda antar adegan bila ada
        if i < len(meta_scenes) - 1:
            next_start = float(meta_scenes[i + 1].get("start", 0.0) or 0.0) * scale
            cur_end = (float(ms.get("start", 0.0) or 0.0) * scale) + dur
            gap = max(0.0, next_start - cur_end)
            dur += gap
        scene_durations.append(max(1.0, dur))
else:
    weights = [max(1, len(s["narration"])) for s in active_scenes]
    w_sum = sum(weights)
    scene_durations = [total_duration * (w / w_sum) for w in weights]

diff = total_duration - sum(scene_durations)
if scene_durations:
    scene_durations[-1] = max(1.0, scene_durations[-1] + diff)


def ass_time(seconds: float) -> str:
    centi = int(round(max(0.0, seconds) * 100))
    hours = centi // 360000
    centi %= 360000
    minutes = centi // 6000
    centi %= 6000
    secs = centi // 100
    centi %= 100
    return f"{hours}:{minutes:02}:{secs:02}.{centi:02}"


def split_chunks(text: str, max_words: int = 7) -> list[str]:
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if not text:
        return []
    clauses = [c.strip() for c in re.split(r"(?<=[,;:.!?])\s+", text) if c.strip()]
    chunks = []
    for clause in clauses:
        words = clause.split()
        for i in range(0, len(words), max_words):
            part = " ".join(words[i:i + max_words]).strip()
            if part:
                chunks.append(part)
    return chunks


subtitle_path = OUTPUT / "subtitles.ass"
if ENABLE_SUBTITLES:
    ass_lines = []
    cursor = 0.0
    for sc, sc_dur in zip(active_scenes, scene_durations):
        sc_start = cursor
        cursor += sc_dur
        chunks = split_chunks(sc["narration"], SUBTITLE_MAX_WORDS)
        if not chunks:
            continue
        c_weights = [max(1, len(c)) for c in chunks]
        c_total = sum(c_weights)
        local_t = sc_start
        for ch, cw in zip(chunks, c_weights):
            c_dur = sc_dur * (cw / c_total)
            safe_ch = ch.replace("{", "(").replace("}", ")")
            ass_lines.append(
                f"Dialogue: 0,{ass_time(local_t)},{ass_time(local_t + c_dur)},"
                f"Default,,0,0,0,,{safe_ch}"
            )
            local_t += c_dur

    ass_header = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {WIDTH}\n"
        f"PlayResY: {HEIGHT}\n"
        "WrapStyle: 0\n"
        "ScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, "
        "PrimaryColour, SecondaryColour, "
        "OutlineColour, BackColour, Bold, "
        "Italic, Underline, StrikeOut, ScaleX, "
        "ScaleY, Spacing, Angle, BorderStyle, "
        "Outline, Shadow, Alignment, MarginL, "
        "MarginR, MarginV, Encoding\n"
        f"Style: Default,{FONT_NAME},{FONT_SIZE},"
        "&H00FFFFFF,&H000000FF,&H00000000,"
        "&H88000000,0,0,0,0,100,100,0,0,1,"
        f"3,2,2,{SUB_MARGIN_SIDE},"
        f"{SUB_MARGIN_SIDE},{SUB_MARGIN_V},1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, "
        "MarginL, MarginR, MarginV, Effect, Text\n"
    )
    subtitle_path.write_text(ass_header + "\n".join(ass_lines) + "\n", encoding="utf-8")
    print("Subtitle ASS berhasil dibuat.")


# ==================================================
# 7. RENDER TIAP ADEGAN & GABUNGKAN DENGAN XFADE
# ==================================================

for old in SCENE_RENDER_DIR.iterdir():
    if old.is_file():
        old.unlink()

UP_W = WIDTH * 2
UP_H = HEIGHT * 2


def motion_expr(kind: int, frames: int):
    n = max(frames - 1, 1)
    p = f"on/{n}"
    zr = round(ZOOM_MAX - 1.0, 4)
    cx = "iw/2-(iw/zoom/2)"
    cy = "ih/2-(ih/zoom/2)"

    if kind == 0:
        return f"1+{zr}*{p}", cx, cy
    if kind == 1:
        return f"{ZOOM_MAX}-{zr}*{p}", cx, cy
    if kind == 2:
        return str(ZOOM_MAX), f"(iw-iw/zoom)*{p}", cy
    if kind == 3:
        return str(ZOOM_MAX), f"(iw-iw/zoom)*(1-{p})", cy
    if kind == 4:
        return str(ZOOM_MAX), cx, f"(ih-ih/zoom)*{p}"
    return f"1+{zr}*{p}", f"(iw-iw/zoom)*{p}", f"(ih-ih/zoom)*(1-{p})"


scene_videos = []
print("\nMERENDER VISUAL PER ADEGAN...")

for idx, (img_path, sc_dur) in enumerate(zip(images, scene_durations)):
    out_clip = SCENE_RENDER_DIR / f"scene_{idx:02d}.mp4"
    # Tambah sedikit buffer durasi bila memakai crossfade antar adegan
    extra_pad = XFADE_DURATION if (len(images) > 1 and XFADE_DURATION > 0 and idx < len(images) - 1) else 0.0
    frames = max(1, math.ceil((sc_dur + extra_pad) * FPS))

    z_expr, x_expr, y_expr = motion_expr(idx % 6, frames)
    zoom_filter = (
        f"zoompan=z='{z_expr}':x='{x_expr}':y='{y_expr}':"
        f"d={frames}:s={WIDTH}x{HEIGHT}:fps={FPS}"
    )
    vf = (
        f"scale={UP_W}:{UP_H}:force_original_aspect_ratio=increase,"
        f"crop={UP_W}:{UP_H},"
        + zoom_filter
        + ",setsar=1"
    )

    subprocess.run(
        [
            "ffmpeg", "-y",
            "-i", str(img_path),
            "-vf", vf,
            "-frames:v", str(frames),
            "-an",
            "-c:v", "libx264",
            "-preset", X264_PRESET,
            "-crf", X264_CRF,
            "-pix_fmt", "yuv420p",
            "-r", str(FPS),
            str(out_clip)
        ],
        check=True
    )
    scene_videos.append(out_clip)
    print(f"  Adegan {idx + 1}/{len(images)} selesai ({sc_dur:.2f}s)")


merged_video = OUTPUT / "merged_long.mp4"

if len(scene_videos) == 1 or XFADE_DURATION <= 0:
    concat_file = OUTPUT / "concat_long.txt"
    with open(concat_file, "w", encoding="utf-8") as f:
        for sv in scene_videos:
            p = str(sv.resolve()).replace("\\", "/").replace("'", "'\\''")
            f.write(f"file '{p}'\n")
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "concat", "-safe", "0",
            "-i", str(concat_file),
            "-c", "copy",
            str(merged_video)
        ],
        check=True
    )
else:
    # Gabungkan klip dengan transisi crossfade bertahap
    inputs = []
    for sv in scene_videos:
        inputs.extend(["-i", str(sv)])

    filter_parts = []
    prev_label = "[0:v]"
    accumulated_offset = 0.0

    for i in range(1, len(scene_videos)):
        cur_clip_dur = get_duration(scene_videos[i - 1])
        xf = min(XFADE_DURATION, max(0.15, cur_clip_dur * 0.25))
        offset = max(0.0, accumulated_offset + cur_clip_dur - xf)
        accumulated_offset = offset
        out_label = f"[v{i}]" if i < len(scene_videos) - 1 else "[vout]"
        filter_parts.append(
            f"{prev_label}[{i}:v]xfade=transition=fade:duration={xf:.3f}:offset={offset:.3f}{out_label}"
        )
        prev_label = out_label

    subprocess.run(
        [
            "ffmpeg", "-y",
            *inputs,
            "-filter_complex", ";".join(filter_parts),
            "-map", "[vout]",
            "-c:v", "libx264",
            "-preset", X264_PRESET,
            "-crf", X264_CRF,
            "-pix_fmt", "yuv420p",
            "-r", str(FPS),
            str(merged_video)
        ],
        check=True
    )

print("Visual gabungan berhasil dibuat.")


# ==================================================
# 8. MIX AUDIO (NARASI + BGM OPSIONAL) & SUBTITLE FINAL
# ==================================================

final_video = OUTPUT / "long_video.mp4"
bgm_path = Path(BGM_FILE) if BGM_FILE else None
has_bgm = bool(bgm_path and bgm_path.exists() and bgm_path.is_file())

vf_final = []
if ENABLE_SUBTITLES and subtitle_path.exists():
    sub_abs = str(subtitle_path.resolve()).replace("\\", "/").replace(":", "\\:")
    vf_final.append(f"ass=filename='{sub_abs}'")

cmd_final = ["ffmpeg", "-y", "-i", str(merged_video), "-i", str(audio_path)]

if has_bgm:
    cmd_final.extend(["-stream_loop", "-1", "-i", str(bgm_path)])
    filter_complex_audio = (
        f"[2:a]volume={BGM_VOLUME}[bgm];"
        f"[1:a][bgm]amix=inputs=2:duration=first:dropout_transition=2[aout]"
    )
    cmd_final.extend(["-filter_complex", filter_complex_audio])
    audio_map = "[aout]"
else:
    audio_map = "1:a:0"

if vf_final:
    cmd_final.extend(["-vf", ",".join(vf_final)])

cmd_final.extend([
    "-map", "0:v:0",
    "-map", audio_map,
    "-c:v", "libx264",
    "-preset", X264_PRESET,
    "-crf", X264_CRF,
    "-pix_fmt", "yuv420p",
    "-r", str(FPS),
    "-c:a", "aac",
    "-b:a", "192k",
    "-shortest",
    "-movflags", "+faststart",
    str(final_video)
])

print("\nMERENDER VIDEO PANJANG FINAL...")
subprocess.run(cmd_final, check=True)

final_dur = get_duration(final_video)
print("\n====================================")
print("VIDEO PANJANG CERITA FIKSI SELESAI!")
print("====================================")
print(f"Judul     : {title}")
print(f"File      : {final_video}")
print(f"Durasi    : {final_dur:.2f} detik ({final_dur / 60:.2f} menit)")
print(f"Resolusi  : {WIDTH}x{HEIGHT} @ {FPS}fps")
print(f"BGM aktif : {'Ya (' + str(bgm_path) + ')' if has_bgm else 'Tidak'}")
print("====================================")
