import os
import re
import json
import time
import math
import shutil
import base64
import hashlib
import asyncio
import random
import subprocess
import urllib.error
import urllib.request
import urllib.parse

from pathlib import Path
from html import unescape

import edge_tts


# ==================================================
# 1. PENGATURAN VIDEO
# ==================================================

OUTPUT = Path("output")
VISUAL_DIR = OUTPUT / "visuals"

CACHE_DIR = Path("cache/visuals")
SEARCH_CACHE = CACHE_DIR / "search"
IMAGE_CACHE = CACHE_DIR / "images"

OUTPUT.mkdir(exist_ok=True)
VISUAL_DIR.mkdir(exist_ok=True)
SEARCH_CACHE.mkdir(parents=True, exist_ok=True)
IMAGE_CACHE.mkdir(parents=True, exist_ok=True)

WIDTH = 1080
HEIGHT = 1920
FPS = 30

VOICE = os.getenv("EDGE_VOICE", "id-ID-ArdiNeural")
VOICE_RATE = os.getenv("EDGE_RATE", "+2%")

MAX_IMAGES = 8
MIN_IMAGES = 3

# Kualitas encoding (keseimbangan ketajaman & waktu render di CI)
X264_PRESET = os.getenv("X264_PRESET", "fast")
X264_CRF = os.getenv("X264_CRF", "19")

API_URL = "https://commons.wikimedia.org/w/api.php"

USER_AGENT = os.getenv(
    "WM_USER_AGENT",
    "YouTubeShortsGenerator/2.2 "
    "(https://github.com/abimatahafiz132/youtube-automation; "
    "contact@example.com)"
)

PEXELS_API_KEY = os.getenv("PEXELS_API_KEY", "").strip()
PIXABAY_API_KEY = os.getenv("PIXABAY_API_KEY", "").strip()

MIN_INTERVAL = float(os.getenv("MIN_INTERVAL", "2.5"))
MAX_RETRIES = 5
COMMONS_MAX_FAILS = 3

# Visual AI : auto | gemini | pollinations | none
AI_IMAGE_PROVIDER = os.getenv("AI_IMAGE_PROVIDER", "auto").lower().strip()

# Suara AI  : auto | gemini | edge
AUDIO_PROVIDER = os.getenv("AUDIO_PROVIDER", "auto").lower().strip()

GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_BASE = os.getenv(
    "GEMINI_BASE",
    "https://generativelanguage.googleapis.com/v1beta"
)
GEMINI_IMAGE_MODEL = os.getenv(
    "GEMINI_IMAGE_MODEL", "gemini-2.5-flash-image"
)
GEMINI_TTS_MODEL = os.getenv(
    "GEMINI_TTS_MODEL", "gemini-2.5-flash-preview-tts"
)
GEMINI_VOICE = os.getenv("GEMINI_VOICE", "Charon")

POLLINATIONS_BASE = os.getenv(
    "POLLINATIONS_BASE",
    "https://image.pollinations.ai/prompt"
)
POLLINATIONS_INTERVAL = float(
    os.getenv("POLLINATIONS_INTERVAL", "16")
)

AI_MAX_FAILS = 2

IMAGE_STYLE = (
    "documentary realism, natural lighting, crisp focus, "
    "vertical 9:16 framing, clean composition, no text, no watermark, no logo"
)

ZOOM_MAX = 1.22

# Subtitle (satuan piksel pada video 1080x1920)
SUBTITLE_MAX_WORDS = int(os.getenv("SUBTITLE_MAX_WORDS", "4"))
FONT_NAME = os.getenv("SUBTITLE_FONT", "DejaVu Sans")
FONT_SIZE = int(os.getenv("SUBTITLE_SIZE", "62"))
SUB_MARGIN_V = int(os.getenv("SUB_MARGIN_V", "380"))
SUB_MARGIN_SIDE = int(os.getenv("SUB_MARGIN_SIDE", "90"))


# ==================================================
# 2. CEK FFMPEG
# ==================================================

def check_program(name):
    try:
        subprocess.run(
            [name, "-version"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            check=True
        )
    except Exception:
        raise RuntimeError(f"{name} belum terpasang.")


check_program("ffmpeg")
check_program("ffprobe")
print("FFmpeg siap.")


# ==================================================
# 3. BACA NASKAH AI
# ==================================================

script_path = OUTPUT / "script.json"
if not script_path.exists():
    raise FileNotFoundError("File output/script.json tidak ditemukan.")

with open(script_path, encoding="utf-8") as f:
    data = json.load(f)

title = str(data.get("title", "")).strip()
raw_scenes = data.get("scenes", [])

scenes = []
if isinstance(raw_scenes, list) and raw_scenes:
    for idx, sc in enumerate(raw_scenes, start=1):
        if isinstance(sc, dict):
            nar = re.sub(r"\s+", " ", str(sc.get("narration", "")).strip())
            vq = re.sub(r"\s+", " ", str(sc.get("visual_query", "")).strip())
            if nar:
                scenes.append({
                    "scene": idx,
                    "narration": nar,
                    "visual_query": vq or f"{title} documentary visual {idx}"
                })

narration = re.sub(r"\s+", " ", str(data.get("narration", "")).strip())
if not narration and scenes:
    narration = " ".join(sc["narration"] for sc in scenes).strip()

if not scenes and narration:
    # Pecah narasi menjadi beberapa bagian jika script.json belum punya `scenes`
    sentences = [
        s.strip() for s in re.split(r"(?<=[.!?])\s+", narration) if s.strip()
    ]
    if not sentences:
        sentences = [narration]

    fallback_queries = [
        str(q).strip() for q in data.get("visual_queries", []) if str(q).strip()
    ]
    if not fallback_queries:
        fallback_queries = [
            f"{title} historical photograph",
            f"{title} documentary scene",
            f"{title} scientific illustration",
            f"{title} archive photo"
        ]

    for idx, sent in enumerate(sentences, start=1):
        vq = fallback_queries[(idx - 1) % len(fallback_queries)]
        scenes.append({
            "scene": idx,
            "narration": sent,
            "visual_query": vq
        })

queries = [sc["visual_query"] for sc in scenes][:MAX_IMAGES]

if not title or not narration or not scenes:
    raise RuntimeError("Judul, narasi, atau adegan kosong.")

print("\nJUDUL:", title)
print("JUMLAH ADEGAN:", len(scenes))


# ==================================================
# 4. FUNGSI HTTP (RETRY + BACKOFF + RATE LIMIT)
# ==================================================

_last_request = {}


def throttle(host="default", interval=None):
    if interval is None:
        interval = MIN_INTERVAL

    wait = interval - (time.time() - _last_request.get(host, 0.0))
    if wait > 0:
        time.sleep(wait)

    _last_request[host] = time.time()


def http_fetch(
    url, headers=None, timeout=60, data=None, interval=None, retries=None
):
    request_headers = {"User-Agent": USER_AGENT}
    if headers:
        request_headers.update(headers)

    host = urllib.parse.urlparse(url).netloc
    attempts = retries if retries else MAX_RETRIES

    for attempt in range(attempts):
        throttle(host, interval)

        try:
            request = urllib.request.Request(
                url, data=data, headers=request_headers
            )
            with urllib.request.urlopen(request, timeout=timeout) as response:
                return response.read()

        except urllib.error.HTTPError as e:
            if e.code in (429, 500, 502, 503, 504):
                retry_after = e.headers.get("Retry-After", "") if e.headers else ""
                if retry_after.isdigit():
                    delay = min(int(retry_after), 120)
                else:
                    delay = min(90, 5 * (2 ** attempt))
                delay += random.uniform(0, 2)

                print(
                    f"HTTP {e.code} - tunggu {round(delay)} detik "
                    f"(percobaan {attempt + 1}/{attempts})"
                )
                time.sleep(delay)
                continue

            try:
                body = e.read().decode("utf-8", "ignore")[:300]
            except Exception:
                body = ""
            print("HTTP error:", e.code, body)
            return None

        except Exception as e:
            delay = min(60, 3 * (2 ** attempt)) + random.uniform(0, 2)
            print(
                f"Koneksi gagal: {e} - ulangi dalam {round(delay)} detik"
            )
            time.sleep(delay)

    return None


def get_json(url, headers=None):
    content = http_fetch(url, headers)
    if content is None:
        return None
    try:
        return json.loads(content.decode("utf-8"))
    except Exception:
        return None


def make_key(text):
    return hashlib.sha1(text.encode("utf-8")).hexdigest()[:20]


def cache_get(name):
    path = SEARCH_CACHE / f"{name}.json"
    if path.exists():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return None
    return None


def cache_set(name, value):
    path = SEARCH_CACHE / f"{name}.json"
    path.write_text(
        json.dumps(value, ensure_ascii=False), encoding="utf-8"
    )


def verify_image(path):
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


def download_file(url, destination):
    cached = IMAGE_CACHE / f"{make_key(url)}.img"

    if cached.exists():
        try:
            verify_image(cached)
            shutil.copyfile(cached, destination)
            print("Dari cache:", url[-50:])
            return True
        except Exception:
            cached.unlink(missing_ok=True)

    content = http_fetch(url, timeout=90)
    if content is None or len(content) < 5000:
        print("Download gagal:", url[-60:])
        return False

    try:
        cached.write_bytes(content)
        verify_image(cached)
        shutil.copyfile(cached, destination)
        return True
    except Exception as e:
        print("Gambar tidak valid:", str(e))
        cached.unlink(missing_ok=True)
        destination.unlink(missing_ok=True)
        return False


# ==================================================
# 5. PEMBERSIHAN TEKS & LISENSI
# ==================================================

def clean_text(value):
    value = unescape(str(value or ""))
    value = re.sub(r"<[^>]+>", "", value)
    value = re.sub(r"\s+", " ", value)
    return value.strip()


def usable_license(metadata):
    raw = clean_text(
        metadata.get("LicenseShortName", {}).get("value", "")
    )
    license_name = raw.lower().strip()
    license_name = license_name.replace(
        "creative commons attribution-sharealike", "cc by-sa"
    )
    license_name = license_name.replace(
        "creative commons attribution", "cc by"
    )
    license_name = re.sub(r"\s+", " ", license_name)

    if (
        "public domain" in license_name
        or license_name == "pd"
        or license_name == "cc0"
        or license_name.startswith("cc0 ")
    ):
        return True

    if re.search(r"^cc by(?:-sa)?\s*[1-4](?:\.\d+)?$", license_name):
        return True

    if "gnu free documentation license" in license_name:
        return True

    if "free art license" in license_name:
        return True

    return False


# ==================================================
# 6. SUMBER GAMBAR & AI
# ==================================================

def make_variants(query):
    q = query.strip()
    words = q.split()
    variants = [q]
    if len(words) > 4:
        variants.append(" ".join(words[:4]))

    result = []
    for item in variants:
        item = item.strip()
        if item and item not in result:
            result.append(item)
    return result


commons_fails = 0


def commons_candidates(query):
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
        "gsrlimit": 20,
        "prop": "imageinfo",
        "iiprop": "url|mime|extmetadata",
        "iiurlwidth": 1200
    }
    url = API_URL + "?" + urllib.parse.urlencode(params)
    result = get_json(url)

    if result is None:
        commons_fails += 1
        return []

    commons_fails = 0
    pages = list(result.get("query", {}).get("pages", {}).values())
    candidates = []

    for page in pages:
        image_info = page.get("imageinfo", [])
        if not image_info:
            continue
        info = image_info[0]
        metadata = info.get("extmetadata", {})

        if not usable_license(metadata):
            continue
        if not info.get("mime", "").startswith("image/"):
            continue

        image_url = info.get("thumburl") or info.get("url")
        if not image_url:
            continue

        title_text = page.get("title", "")
        candidates.append({
            "url": image_url,
            "file": title_text,
            "author": clean_text(
                metadata.get("Artist", {}).get("value", "Tidak tercantum")
            ),
            "license": clean_text(
                metadata.get("LicenseShortName", {}).get("value", "Tidak diketahui")
            ),
            "source": (
                "https://commons.wikimedia.org/wiki/"
                + urllib.parse.quote(title_text.replace(" ", "_"))
            )
        })

    cache_set(cache_name, candidates)
    return candidates


def pexels_candidates(query):
    if not PEXELS_API_KEY:
        return []
    cache_name = "pexels_" + make_key(query)
    cached = cache_get(cache_name)
    if cached is not None:
        return cached

    url = "https://api.pexels.com/v1/search?" + urllib.parse.urlencode({
        "query": query,
        "per_page": 8,
        "orientation": "portrait"
    })
    result = get_json(url, {"Authorization": PEXELS_API_KEY})
    if result is None:
        return []

    candidates = []
    for photo in result.get("photos", []):
        src = photo.get("src", {})
        image_url = src.get("portrait") or src.get("large2x") or src.get("large")
        if not image_url:
            continue
        candidates.append({
            "url": image_url,
            "file": "Pexels " + str(photo.get("id", "")),
            "author": photo.get("photographer", "Tidak tercantum"),
            "license": "Pexels License",
            "source": photo.get("url", "")
        })

    cache_set(cache_name, candidates)
    return candidates


def pixabay_candidates(query):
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
        "orientation": "vertical",
        "per_page": 8,
        "safesearch": "true"
    })
    result = get_json(url)
    if result is None:
        return []

    candidates = []
    for hit in result.get("hits", []):
        image_url = hit.get("largeImageURL") or hit.get("webformatURL")
        if not image_url:
            continue
        candidates.append({
            "url": image_url,
            "file": "Pixabay " + str(hit.get("id", "")),
            "author": hit.get("user", "Tidak tercantum"),
            "license": "Pixabay License",
            "source": hit.get("pageURL", "")
        })

    cache_set(cache_name, candidates)
    return candidates


ai_fails = {"gemini": 0, "pollinations": 0}


def gemini_call(model, payload, timeout=180):
    raw = http_fetch(
        f"{GEMINI_BASE}/models/{model}:generateContent",
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": GEMINI_API_KEY
        },
        timeout=timeout,
        data=json.dumps(payload).encode("utf-8"),
        retries=2
    )
    if raw is None:
        return None
    try:
        return json.loads(raw.decode("utf-8"))
    except Exception:
        return None


def gemini_inline_data(result):
    for cand in (result or {}).get("candidates", []):
        parts = cand.get("content", {}).get("parts", [])
        for part in parts:
            inline = part.get("inlineData") or part.get("inline_data")
            if inline and inline.get("data"):
                mime = inline.get("mimeType") or inline.get("mime_type") or ""
                return base64.b64decode(inline["data"]), mime
    return None, ""


def ai_image_gemini(prompt, seed):
    if not GEMINI_API_KEY:
        return None
    payload = {
        "contents": [{
            "parts": [{
                "text": "Create a vertical 9:16 image: " + prompt
            }]
        }]
    }
    result = gemini_call(GEMINI_IMAGE_MODEL, payload)
    data_bytes, _ = gemini_inline_data(result)
    return data_bytes


def ai_image_pollinations(prompt, seed):
    url = (
        POLLINATIONS_BASE
        + "/"
        + urllib.parse.quote(prompt[:450])
        + "?"
        + urllib.parse.urlencode({
            "width": WIDTH,
            "height": HEIGHT,
            "model": "flux",
            "nologo": "true",
            "seed": seed
        })
    )
    return http_fetch(
        url,
        timeout=150,
        interval=POLLINATIONS_INTERVAL,
        retries=3
    )


AI_LABELS = {
    "gemini": f"Google Gemini ({GEMINI_IMAGE_MODEL})",
    "pollinations": "Pollinations.ai (FLUX)"
}


def ai_image_providers():
    if AI_IMAGE_PROVIDER == "none":
        return []
    if AI_IMAGE_PROVIDER == "gemini":
        return [("gemini", ai_image_gemini)]
    if AI_IMAGE_PROVIDER == "pollinations":
        return [("pollinations", ai_image_pollinations)]

    providers = []
    if GEMINI_API_KEY:
        providers.append(("gemini", ai_image_gemini))
    providers.append(("pollinations", ai_image_pollinations))
    return providers


def generate_ai_image(query, destination):
    prompt = f"{query}, {IMAGE_STYLE}"
    cached = IMAGE_CACHE / f"{make_key('ai|' + prompt)}.img"

    if cached.exists():
        try:
            verify_image(cached)
            shutil.copyfile(cached, destination)
            print("Gambar AI dari cache.")
            return {
                "file": "Gambar AI: " + query,
                "author": "AI (cache)",
                "license": "AI-generated",
                "source": "-"
            }
        except Exception:
            cached.unlink(missing_ok=True)

    seed = random.randint(1, 999999)

    for name, function in ai_image_providers():
        if ai_fails[name] >= AI_MAX_FAILS:
            continue

        print("Membuat gambar AI dengan", name, "...")
        data_bytes = function(prompt, seed)
        if not data_bytes or len(data_bytes) < 5000:
            ai_fails[name] += 1
            print("Gambar AI gagal:", name)
            continue

        try:
            cached.write_bytes(data_bytes)
            verify_image(cached)
            shutil.copyfile(cached, destination)
        except Exception as e:
            ai_fails[name] += 1
            print("Gambar AI tidak valid:", str(e))
            cached.unlink(missing_ok=True)
            destination.unlink(missing_ok=True)
            continue

        ai_fails[name] = 0
        return {
            "file": "Gambar AI: " + query,
            "author": AI_LABELS[name],
            "license": "AI-generated",
            "source": "-"
        }

    return None


PLACEHOLDER_COLORS = [
    "0x1b2a49", "0x2d1b49", "0x1b4944",
    "0x49291b", "0x1b3a49", "0x3a1b49"
]


def make_placeholder(destination, index):
    color = PLACEHOLDER_COLORS[index % len(PLACEHOLDER_COLORS)]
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


def collect_visuals():
    for old in VISUAL_DIR.iterdir():
        if old.is_file():
            old.unlink()

    images = []
    credits = []
    seen = set()
    sources = [commons_candidates, pexels_candidates, pixabay_candidates]

    for original_query in queries:
        if len(images) >= MAX_IMAGES:
            break

        print("\nMencari visual:", original_query)
        found_for_query = False

        if AI_IMAGE_PROVIDER != "none":
            destination = VISUAL_DIR / f"scene_{len(images) + 1}.jpg"
            item = generate_ai_image(original_query, destination)
            if item:
                images.append(destination)
                credits.append(item)
                print("BERHASIL (AI):", destination)
                continue
            print("AI gagal, memakai foto dari internet.")

        for source in sources:
            for q in make_variants(original_query):
                candidates = list(source(q))
                if not candidates:
                    continue
                random.shuffle(candidates)

                for item in candidates[:6]:
                    if item["url"] in seen:
                        continue
                    destination = VISUAL_DIR / f"scene_{len(images) + 1}.jpg"
                    seen.add(item["url"])
                    if not download_file(item["url"], destination):
                        continue
                    images.append(destination)
                    credits.append(item)
                    print("BERHASIL:", destination)
                    found_for_query = True
                    break

                if found_for_query:
                    break
            if found_for_query:
                break

        if not found_for_query:
            print("Gambar tidak ditemukan:", original_query)

    if len(images) < MIN_IMAGES:
        index = 0
        while len(images) < MIN_IMAGES:
            destination = VISUAL_DIR / f"scene_{len(images) + 1}.jpg"
            make_placeholder(destination, index)
            images.append(destination)
            index += 1

    credit_path = OUTPUT / "visual_credits.txt"
    with open(credit_path, "w", encoding="utf-8") as f:
        f.write("KREDIT SUMBER GAMBAR\n====================\n\n")
        for item in credits:
            f.write(
                f"File: {item['file']}\n"
                f"Author: {item['author']}\n"
                f"License: {item['license']}\n"
                f"Source: {item['source']}\n\n"
            )

    return images


print("\nMENCARI VISUAL...")
images = collect_visuals()
print("\nTOTAL GAMBAR:", len(images))


# ==================================================
# 7. MEMBUAT SUARA NARASI & DURASI
# ==================================================

audio_path = OUTPUT / "narration.mp3"


async def create_voice_edge():
    communicate = edge_tts.Communicate(
        narration, VOICE, rate=VOICE_RATE, volume="+0%"
    )
    await communicate.save(str(audio_path))


def create_voice_gemini():
    if not GEMINI_API_KEY:
        return False

    payload = {
        "contents": [{
            "parts": [{
                "text": (
                    "Bacakan narasi edukasi berikut dengan jelas, alami, "
                    "dan terstruktur: " + narration
                )
            }]
        }],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {
                "voiceConfig": {
                    "prebuiltVoiceConfig": {
                        "voiceName": GEMINI_VOICE
                    }
                }
            }
        }
    }

    result = gemini_call(GEMINI_TTS_MODEL, payload, timeout=240)
    pcm, mime = gemini_inline_data(result)
    if not pcm or len(pcm) < 10000:
        print("Gemini TTS gagal.")
        return False

    rate = 24000
    match = re.search(r"rate=(\d+)", mime or "")
    if match:
        rate = int(match.group(1))

    pcm_path = OUTPUT / "narration.pcm"
    pcm_path.write_bytes(pcm)

    try:
        subprocess.run(
            [
                "ffmpeg", "-y",
                "-f", "s16le", "-ar", str(rate), "-ac", "1",
                "-i", str(pcm_path),
                "-b:a", "160k",
                str(audio_path)
            ],
            capture_output=True,
            check=True
        )
        return True
    except Exception as e:
        print("Konversi audio Gemini gagal:", str(e))
        return False
    finally:
        pcm_path.unlink(missing_ok=True)


def get_duration(path):
    result = subprocess.run(
        [
            "ffprobe", "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(path)
        ],
        capture_output=True,
        text=True,
        check=True
    )
    return float(result.stdout.strip())


print("\nMEMBUAT SUARA NARASI...")
voice_used = ""

if AUDIO_PROVIDER in ("auto", "gemini") and GEMINI_API_KEY:
    if create_voice_gemini() and audio_path.exists() and get_duration(audio_path) > 2:
        voice_used = f"Gemini TTS ({GEMINI_VOICE})"
    else:
        audio_path.unlink(missing_ok=True)
        print("Beralih ke edge-tts.")

if not voice_used:
    asyncio.run(create_voice_edge())
    voice_used = f"edge-tts ({VOICE})"

if not audio_path.exists():
    raise RuntimeError("Audio narasi gagal dibuat.")

duration = get_duration(audio_path)
if duration <= 0:
    raise RuntimeError("Durasi audio tidak valid.")

print("Suara narasi:", voice_used)
print("Durasi narasi:", round(duration, 2), "detik")


# ==================================================
# 8. HITUNG DURASI PER ADEGAN & SUBTITLE ASS
# ==================================================

# Sesuaikan daftar adegan dengan jumlah gambar yang tersedia
active_scenes = scenes[:len(images)]
if len(active_scenes) < len(images):
    for extra_idx in range(len(active_scenes), len(images)):
        active_scenes.append({
            "scene": extra_idx + 1,
            "narration": "",
            "visual_query": queries[extra_idx] if extra_idx < len(queries) else title
        })

# Bobot durasi tiap adegan berdasarkan panjang karakter narasi
weights = [max(1, len(sc["narration"])) for sc in active_scenes]
total_weight = sum(weights)

scene_durations = [
    duration * (w / total_weight) for w in weights
]

# Koreksi selisih pembulatan agar jumlah durasi adegan sama persis dengan durasi audio
diff = duration - sum(scene_durations)
if scene_durations:
    scene_durations[-1] = max(0.5, scene_durations[-1] + diff)


def ass_time(seconds):
    centi = int(round(max(0.0, seconds) * 100))
    hours = centi // 360000
    centi %= 360000
    minutes = centi // 6000
    centi %= 6000
    secs = centi // 100
    centi %= 100
    return f"{hours}:{minutes:02}:{secs:02}.{centi:02}"


def split_scene_into_chunks(text, max_words=4):
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if not text:
        return []

    # Pecah dulu pada jeda tanda baca bila memungkinkan
    clauses = [c.strip() for c in re.split(r"(?<=[,;:.!?])\s+", text) if c.strip()]
    chunks = []

    for clause in clauses:
        words = clause.split()
        for i in range(0, len(words), max_words):
            part = " ".join(words[i:i + max_words]).strip()
            if part:
                chunks.append(part)

    return chunks


def build_subtitles_ass(scene_list, durations):
    ass_lines = []
    cursor_time = 0.0

    for sc, sc_dur in zip(scene_list, durations):
        sc_start = cursor_time
        sc_end = cursor_time + sc_dur
        cursor_time = sc_end

        chunks = split_scene_into_chunks(sc["narration"], SUBTITLE_MAX_WORDS)
        if not chunks:
            continue

        chunk_weights = [max(1, len(c)) for c in chunks]
        chunk_total = sum(chunk_weights)
        local_cursor = sc_start

        for chunk, cw in zip(chunks, chunk_weights):
            c_dur = sc_dur * (cw / chunk_total)
            c_start = local_cursor
            c_end = local_cursor + c_dur
            local_cursor = c_end

            safe_text = chunk.replace("{", "(").replace("}", ")")
            ass_lines.append(
                f"Dialogue: 0,{ass_time(c_start)},{ass_time(c_end)},"
                f"Default,,0,0,0,,{safe_text}"
            )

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
        "&H88000000,-1,0,0,0,100,100,0,0,1,"
        f"4,2,2,{SUB_MARGIN_SIDE},"
        f"{SUB_MARGIN_SIDE},{SUB_MARGIN_V},1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, "
        "MarginL, MarginR, MarginV, Effect, Text\n"
    )

    ass_path = OUTPUT / "subtitles.ass"
    ass_path.write_text(
        ass_header + "\n".join(ass_lines) + "\n",
        encoding="utf-8"
    )
    return ass_path


subtitle_path = build_subtitles_ass(active_scenes, scene_durations)
print("Subtitle ASS berhasil dibuat.")


# ==================================================
# 9. RENDER ADEGAN & GABUNGKAN VIDEO FINAL
# ==================================================

UP_W = WIDTH * 2
UP_H = HEIGHT * 2


def motion_expr(kind, frames):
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


scene_files = []
print("\nMERENDER VISUAL PER ADEGAN...")

for index, (image_path, sc_dur) in enumerate(zip(images, scene_durations)):
    scene_path = OUTPUT / f"scene_render_{index:02}.mp4"
    frames = max(1, math.ceil(sc_dur * FPS))

    zoom_expr, x_expr, y_expr = motion_expr(index % 6, frames)
    zoom_filter = (
        f"zoompan=z='{zoom_expr}':x='{x_expr}':y='{y_expr}':"
        f"d={frames}:s={WIDTH}x{HEIGHT}:fps={FPS}"
    )

    video_filter = (
        f"scale={UP_W}:{UP_H}:force_original_aspect_ratio=increase,"
        f"crop={UP_W}:{UP_H},"
        + zoom_filter
        + ",setsar=1"
    )

    subprocess.run(
        [
            "ffmpeg", "-y",
            "-i", str(image_path),
            "-vf", video_filter,
            "-frames:v", str(frames),
            "-an",
            "-c:v", "libx264",
            "-preset", X264_PRESET,
            "-crf", X264_CRF,
            "-pix_fmt", "yuv420p",
            "-r", str(FPS),
            str(scene_path)
        ],
        check=True
    )

    scene_files.append(scene_path)
    print(f"Adegan {index + 1}/{len(images)} selesai ({round(sc_dur, 2)}s)")


concat_path = OUTPUT / "concat.txt"
with open(concat_path, "w", encoding="utf-8") as f:
    for scene in scene_files:
        resolved = str(scene.resolve()).replace("\\", "/").replace("'", "'\\''")
        f.write(f"file '{resolved}'\n")

merged_path = OUTPUT / "merged.mp4"
subprocess.run(
    [
        "ffmpeg", "-y",
        "-f", "concat", "-safe", "0",
        "-i", str(concat_path),
        "-c", "copy",
        str(merged_path)
    ],
    check=True
)

final_path = OUTPUT / "video.mp4"
subtitle_abs = str(subtitle_path.resolve()).replace("\\", "/").replace(":", "\\:")
subtitle_filter = f"ass=filename='{subtitle_abs}'"

print("\nRENDER VIDEO FINAL...")
subprocess.run(
    [
        "ffmpeg", "-y",
        "-i", str(merged_path),
        "-i", str(audio_path),
        "-vf", subtitle_filter,
        "-map", "0:v:0",
        "-map", "1:a:0",
        "-c:v", "libx264",
        "-preset", X264_PRESET,
        "-crf", X264_CRF,
        "-pix_fmt", "yuv420p",
        "-r", str(FPS),
        "-c:a", "aac",
        "-b:a", "192k",
        "-shortest",
        "-movflags", "+faststart",
        str(final_path)
    ],
    check=True
)

print("\nSELESAI! File video tersimpan di:", final_path)
