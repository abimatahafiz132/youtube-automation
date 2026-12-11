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

# Cache dipisah dari output supaya tidak terhapus
# dan bisa disimpan lewat actions/cache.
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

VOICE = "id-ID-ArdiNeural"

MAX_IMAGES = 8
MIN_IMAGES = 3

API_URL = "https://commons.wikimedia.org/w/api.php"

# WAJIB: isi dengan kontak asli lewat environment variable
# WM_USER_AGENT di workflow. User-Agent yang jelas membuat
# Wikimedia jauh lebih jarang memblokir (HTTP 429).
USER_AGENT = os.getenv(
    "WM_USER_AGENT",
    "YouTubeShortsGenerator/2.1 "
    "(https://github.com/abimatahafiz132/youtube-automation; "
    "email@contoh.com)"
)

# Sumber cadangan (opsional, gratis)
PEXELS_API_KEY = os.getenv("PEXELS_API_KEY", "")
PIXABAY_API_KEY = os.getenv("PIXABAY_API_KEY", "")

# Pengaturan anti rate limit
MIN_INTERVAL = float(os.getenv("MIN_INTERVAL", "2.5"))  # jeda antar request (detik)
MAX_RETRIES = 5         # percobaan ulang per request
COMMONS_MAX_FAILS = 3   # setelah gagal sebanyak ini, lewati Commons

# --------------------------------------------------
# Pengaturan AI (semua bisa diubah lewat environment)
# --------------------------------------------------
# Visual AI : auto | gemini | pollinations | none
AI_IMAGE_PROVIDER = os.getenv("AI_IMAGE_PROVIDER", "auto").lower()

# Suara AI  : auto | gemini | edge
AUDIO_PROVIDER = os.getenv("AUDIO_PROVIDER", "auto").lower()

# Gemini (berbayar untuk gambar; opsional untuk suara)
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "")
GEMINI_BASE = os.getenv(
    "GEMINI_BASE",
    "https://generativelanguage.googleapis.com/v1beta"
)
GEMINI_IMAGE_MODEL = os.getenv(
    "GEMINI_IMAGE_MODEL", "gemini-2.5-flash-image"
)
GEMINI_TTS_MODEL = os.getenv(
    "GEMINI_TTS_MODEL", "gemini-3.1-flash-tts-preview"
)
GEMINI_VOICE = os.getenv("GEMINI_VOICE", "Charon")

# Pollinations (gratis, tanpa API key; anonim dibatasi
# sekitar 1 request per 15 detik)
POLLINATIONS_BASE = os.getenv(
    "POLLINATIONS_BASE",
    "https://image.pollinations.ai/prompt"
)
POLLINATIONS_INTERVAL = float(
    os.getenv("POLLINATIONS_INTERVAL", "16")
)

AI_MAX_FAILS = 2   # lewati provider AI setelah gagal sebanyak ini

IMAGE_STYLE = (
    "photorealistic, cinematic lighting, vertical 9:16 "
    "composition, high detail, no text, no watermark, no logo"
)

# Efek gerak (zoom/pan)
ZOOM_MAX = 1.25

# Subtitle (satuan piksel pada video 1080x1920)
SUBTITLE_WORDS = 4
FONT_SIZE = 64
SUB_MARGIN_V = 380      # jarak dari bawah (di atas area tombol Shorts)
SUB_MARGIN_SIDE = 90    # margin kiri dan kanan


# ==================================================
# 2. CEK FFmpeg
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
        raise RuntimeError(
            name + " belum terpasang."
        )


check_program("ffmpeg")
check_program("ffprobe")

print("FFmpeg siap.")


# ==================================================
# 3. BACA NASKAH AI
# ==================================================

script_path = OUTPUT / "script.json"

if not script_path.exists():
    raise FileNotFoundError(
        "File output/script.json tidak ditemukan."
    )

with open(
    script_path,
    encoding="utf-8"
) as f:
    data = json.load(f)

title = str(data.get("title", "")).strip()

narration = str(
    data.get("narration", "")
).strip()

queries = data.get("visual_queries", [])

if not title or not narration:
    raise RuntimeError(
        "Judul atau narasi kosong."
    )

# Kompatibilitas jika generate.py belum
# menghasilkan visual_queries.
if not queries:

    print(
        "visual_queries tidak ditemukan. "
        "Membuat kata kunci cadangan."
    )

    queries = [
        title + " historical photograph",
        title + " documentary image",
        title + " historical illustration",
        title + " archive photograph",
        title
    ]

queries = [
    str(q).strip()
    for q in queries
    if str(q).strip()
]

print("\nJUDUL:", title)
print("JUMLAH KATA KUNCI:", len(queries))


# ==================================================
# 4. FUNGSI HTTP (RETRY + BACKOFF + RATE LIMIT)
# ==================================================

_last_request = {}


def throttle(host="default", interval=None):

    if interval is None:
        interval = MIN_INTERVAL

    wait = interval - (
        time.time() - _last_request.get(host, 0.0)
    )

    if wait > 0:
        time.sleep(wait)

    _last_request[host] = time.time()


def http_fetch(url, headers=None, timeout=60,
               data=None, interval=None, retries=None):
    """
    Ambil isi URL sebagai bytes (GET, atau POST bila
    `data` diisi). Mengulang otomatis saat 429/5xx dan
    menghormati header Retry-After. Return None jika gagal.
    """

    request_headers = {
        "User-Agent": USER_AGENT
    }

    if headers:
        request_headers.update(headers)

    host = urllib.parse.urlparse(url).netloc

    attempts = retries if retries else MAX_RETRIES

    for attempt in range(attempts):

        throttle(host, interval)

        try:

            request = urllib.request.Request(
                url,
                data=data,
                headers=request_headers
            )

            with urllib.request.urlopen(
                request,
                timeout=timeout
            ) as response:

                return response.read()

        except urllib.error.HTTPError as e:

            if e.code in (429, 500, 502, 503, 504):

                retry_after = ""

                if e.headers:
                    retry_after = e.headers.get(
                        "Retry-After", ""
                    )

                if retry_after.isdigit():
                    delay = min(
                        int(retry_after), 120
                    )
                else:
                    delay = min(
                        90, 5 * (2 ** attempt)
                    )

                delay += random.uniform(0, 2)

                print(
                    "HTTP", e.code,
                    "- tunggu", round(delay),
                    "detik (percobaan",
                    attempt + 1, "/",
                    attempts, ")"
                )

                time.sleep(delay)

                continue

            try:
                body = e.read().decode(
                    "utf-8", "ignore"
                )[:300]
            except Exception:
                body = ""

            print("HTTP error:", e.code, body)

            return None

        except Exception as e:

            delay = min(
                60, 3 * (2 ** attempt)
            ) + random.uniform(0, 2)

            print(
                "Koneksi gagal:",
                str(e),
                "- ulangi dalam",
                round(delay), "detik"
            )

            time.sleep(delay)

    return None


def get_json(url, headers=None):

    content = http_fetch(url, headers)

    if content is None:
        return None

    try:
        return json.loads(
            content.decode("utf-8")
        )

    except Exception:
        return None


def make_key(text):

    return hashlib.sha1(
        text.encode("utf-8")
    ).hexdigest()[:20]


def cache_get(name):

    path = SEARCH_CACHE / (name + ".json")

    if path.exists():

        try:
            return json.loads(
                path.read_text(encoding="utf-8")
            )
        except Exception:
            return None

    return None


def cache_set(name, value):

    path = SEARCH_CACHE / (name + ".json")

    path.write_text(
        json.dumps(
            value,
            ensure_ascii=False
        ),
        encoding="utf-8"
    )


def verify_image(path):

    subprocess.run(
        [
            "ffprobe",
            "-v", "error",
            "-show_entries",
            "stream=codec_type,width,height",
            "-of", "json",
            str(path)
        ],
        capture_output=True,
        check=True
    )


def download_file(url, destination):

    cached = IMAGE_CACHE / (
        make_key(url) + ".img"
    )

    # Pakai cache bila ada dan valid.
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
# 5. PEMBERSIHAN TEKS
# ==================================================

def clean_text(value):

    value = unescape(str(value or ""))

    value = re.sub(
        r"<[^>]+>",
        "",
        value
    )

    value = re.sub(
        r"\s+",
        " ",
        value
    )

    return value.strip()


# ==================================================
# 6. PEMERIKSAAN LISENSI
# ==================================================

def usable_license(metadata):

    raw = clean_text(
        metadata.get(
            "LicenseShortName", {}
        ).get("value", "")
    )

    license_name = raw.lower().strip()

    # Normalisasi nama lisensi Commons.
    license_name = license_name.replace(
        "creative commons attribution-sharealike",
        "cc by-sa"
    )

    license_name = license_name.replace(
        "creative commons attribution",
        "cc by"
    )

    license_name = re.sub(
        r"\s+",
        " ",
        license_name
    )

    # Public domain.
    if (
        "public domain" in license_name
        or license_name == "pd"
        or license_name == "cc0"
        or license_name.startswith("cc0 ")
    ):
        return True

    # CC BY dan CC BY-SA.
    if re.search(
        r"^cc by(?:-sa)?\s*[1-4](?:\.\d+)?$",
        license_name
    ):
        return True

    # Lisensi GNU FDL.
    if "gnu free documentation license" in license_name:
        return True

    # Free Art License.
    if "free art license" in license_name:
        return True

    return False


# ==================================================
# 7. VARIASI KATA KUNCI
# ==================================================

def make_variants(query):
    """
    Hanya 2 variasi (asli + versi pendek) supaya
    jumlah request tetap kecil.
    """

    query = query.strip()

    words = query.split()

    variants = [query]

    if len(words) > 4:
        variants.append(" ".join(words[:4]))

    result = []

    for item in variants:

        item = item.strip()

        if item and item not in result:
            result.append(item)

    return result


# ==================================================
# 8. SUMBER GAMBAR
# ==================================================

commons_fails = 0


def commons_candidates(query):
    """
    Satu request saja per kata kunci
    (generator=search), hasil di-cache.
    """

    global commons_fails

    cache_name = "commons_" + make_key(query)

    cached = cache_get(cache_name)

    if cached is not None:
        print("Hasil dari cache:", len(cached))
        return cached

    if commons_fails >= COMMONS_MAX_FAILS:
        print(
            "Commons dilewati "
            "(terlalu banyak kegagalan)."
        )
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

    url = (
        API_URL
        + "?"
        + urllib.parse.urlencode(params)
    )

    result = get_json(url)

    if result is None:
        commons_fails += 1
        return []  # jangan di-cache

    commons_fails = 0

    pages = list(
        result.get("query", {})
        .get("pages", {})
        .values()
    )

    candidates = []

    for page in pages:

        image_info = page.get("imageinfo", [])

        if not image_info:
            continue

        info = image_info[0]

        metadata = info.get("extmetadata", {})

        license_name = clean_text(
            metadata.get(
                "LicenseShortName", {}
            ).get("value", "Tidak diketahui")
        )

        if not usable_license(metadata):
            continue

        if not info.get(
            "mime", ""
        ).startswith("image/"):
            continue

        image_url = (
            info.get("thumburl")
            or info.get("url")
        )

        if not image_url:
            continue

        title_text = page.get("title", "")

        candidates.append({
            "url": image_url,
            "file": title_text,
            "author": clean_text(
                metadata.get(
                    "Artist", {}
                ).get(
                    "value", "Tidak tercantum"
                )
            ),
            "license": license_name,
            "source": (
                "https://commons.wikimedia.org/wiki/"
                + urllib.parse.quote(
                    title_text.replace(" ", "_")
                )
            )
        })

    cache_set(cache_name, candidates)

    print(
        "Commons:",
        len(pages), "hasil,",
        len(candidates), "lolos lisensi"
    )

    return candidates


def pexels_candidates(query):

    if not PEXELS_API_KEY:
        return []

    cache_name = "pexels_" + make_key(query)

    cached = cache_get(cache_name)

    if cached is not None:
        return cached

    url = (
        "https://api.pexels.com/v1/search?"
        + urllib.parse.urlencode({
            "query": query,
            "per_page": 8,
            "orientation": "portrait"
        })
    )

    result = get_json(
        url,
        {"Authorization": PEXELS_API_KEY}
    )

    if result is None:
        return []

    candidates = []

    for photo in result.get("photos", []):

        src = photo.get("src", {})

        image_url = (
            src.get("portrait")
            or src.get("large2x")
            or src.get("large")
        )

        if not image_url:
            continue

        candidates.append({
            "url": image_url,
            "file": "Pexels " + str(photo.get("id", "")),
            "author": photo.get(
                "photographer", "Tidak tercantum"
            ),
            "license": "Pexels License",
            "source": photo.get("url", "")
        })

    cache_set(cache_name, candidates)

    print("Pexels:", len(candidates), "hasil")

    return candidates


def pixabay_candidates(query):

    if not PIXABAY_API_KEY:
        return []

    cache_name = "pixabay_" + make_key(query)

    cached = cache_get(cache_name)

    if cached is not None:
        return cached

    url = (
        "https://pixabay.com/api/?"
        + urllib.parse.urlencode({
            "key": PIXABAY_API_KEY,
            "q": query,
            "image_type": "photo",
            "orientation": "vertical",
            "per_page": 8,
            "safesearch": "true"
        })
    )

    result = get_json(url)

    if result is None:
        return []

    candidates = []

    for hit in result.get("hits", []):

        image_url = (
            hit.get("largeImageURL")
            or hit.get("webformatURL")
        )

        if not image_url:
            continue

        candidates.append({
            "url": image_url,
            "file": "Pixabay " + str(hit.get("id", "")),
            "author": hit.get(
                "user", "Tidak tercantum"
            ),
            "license": "Pixabay License",
            "source": hit.get("pageURL", "")
        })

    cache_set(cache_name, candidates)

    print("Pixabay:", len(candidates), "hasil")

    return candidates


# ==================================================
# 8B. VISUAL BUATAN AI
# ==================================================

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
    """Ambil data biner (gambar/audio) dari respons Gemini."""

    for cand in (result or {}).get("candidates", []):

        parts = cand.get("content", {}).get("parts", [])

        for part in parts:

            inline = (
                part.get("inlineData")
                or part.get("inline_data")
            )

            if inline and inline.get("data"):

                mime = (
                    inline.get("mimeType")
                    or inline.get("mime_type")
                    or ""
                )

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

    data, _ = gemini_inline_data(result)

    return data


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
    "gemini": "Google Gemini (" + GEMINI_IMAGE_MODEL + ")",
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
    """
    Buat 1 gambar dari teks. Return dict kredit,
    atau None jika semua provider AI gagal.
    """

    prompt = f"{query}, {IMAGE_STYLE}"

    cached = IMAGE_CACHE / (
        make_key("ai|" + prompt) + ".img"
    )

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

        data = function(prompt, seed)

        if not data or len(data) < 5000:

            ai_fails[name] += 1

            print("Gambar AI gagal:", name)

            continue

        try:

            cached.write_bytes(data)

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


# ==================================================
# 9. PLACEHOLDER (JIKA SEMUA SUMBER GAGAL)
# ==================================================

PLACEHOLDER_COLORS = [
    "0x1b2a49", "0x2d1b49", "0x1b4944",
    "0x49291b", "0x1b3a49", "0x3a1b49"
]


def make_placeholder(destination, index):

    color = PLACEHOLDER_COLORS[
        index % len(PLACEHOLDER_COLORS)
    ]

    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "lavfi",
            "-i",
            f"color=c={color}:s={WIDTH}x{HEIGHT}",
            "-frames:v", "1",
            str(destination)
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=True
    )


# ==================================================
# 10. MENGUMPULKAN GAMBAR
# ==================================================

def collect_visuals():

    # Hapus gambar lama.
    for old in VISUAL_DIR.iterdir():

        if old.is_file():
            old.unlink()

    images = []
    credits = []
    seen = set()

    sources = [
        commons_candidates,
        pexels_candidates,
        pixabay_candidates
    ]

    for original_query in queries:

        if len(images) >= MAX_IMAGES:
            break

        print(
            "\nMencari visual:",
            original_query
        )

        found_for_query = False

        # Langkah 1: coba buat gambar dengan AI.
        if AI_IMAGE_PROVIDER != "none":

            number = len(images) + 1

            destination = (
                VISUAL_DIR / f"scene_{number}.jpg"
            )

            item = generate_ai_image(
                original_query,
                destination
            )

            if item:

                images.append(destination)

                credits.append(item)

                print("BERHASIL (AI):", destination)

                continue

            print(
                "AI gagal, memakai foto dari internet."
            )

        # Langkah 2: foto dari Commons/Pexels/Pixabay.
        for source in sources:

            for query in make_variants(
                original_query
            ):

                print(
                    "Kata kunci:",
                    query,
                    "(" + source.__name__ + ")"
                )

                candidates = list(
                    source(query)
                )

                if not candidates:
                    continue

                random.shuffle(candidates)

                for item in candidates[:6]:

                    if item["url"] in seen:
                        continue

                    number = len(images) + 1

                    destination = (
                        VISUAL_DIR
                        / f"scene_{number}.jpg"
                    )

                    print(
                        "Mengunduh:",
                        item["file"],
                        "|",
                        item["license"]
                    )

                    seen.add(item["url"])

                    if not download_file(
                        item["url"],
                        destination
                    ):
                        continue

                    images.append(destination)

                    credits.append(item)

                    print(
                        "BERHASIL:",
                        destination
                    )

                    found_for_query = True

                    break

                if found_for_query:
                    break

            if found_for_query:
                break

        if not found_for_query:

            print(
                "Gambar tidak ditemukan:",
                original_query
            )

    # Isi dengan placeholder bila kurang,
    # supaya video tetap bisa dirender.
    if len(images) < MIN_IMAGES:

        print(
            "\nPERINGATAN: gambar kurang ("
            + str(len(images)) + "/"
            + str(MIN_IMAGES)
            + "). Membuat placeholder."
        )

        index = 0

        while len(images) < MIN_IMAGES:

            destination = (
                VISUAL_DIR
                / f"scene_{len(images) + 1}.jpg"
            )

            make_placeholder(
                destination,
                index
            )

            images.append(destination)

            index += 1

    # Simpan daftar kredit.
    credit_path = (
        OUTPUT / "visual_credits.txt"
    )

    with open(
        credit_path,
        "w",
        encoding="utf-8"
    ) as f:

        f.write(
            "KREDIT SUMBER GAMBAR\n"
            "====================\n\n"
        )

        for item in credits:

            f.write(
                "File: "
                + item["file"]
                + "\n"
            )

            f.write(
                "Author: "
                + item["author"]
                + "\n"
            )

            f.write(
                "License: "
                + item["license"]
                + "\n"
            )

            f.write(
                "Source: "
                + item["source"]
                + "\n\n"
            )

    return images


# ==================================================
# 11. CARI GAMBAR GRATIS
# ==================================================

print("\nMENCARI GAMBAR GRATIS...")

images = collect_visuals()

print(
    "\nTOTAL GAMBAR:",
    len(images)
)

if len(images) == 0:

    raise RuntimeError(
        "Tidak ada gambar sama sekali. "
        "Periksa koneksi dan User-Agent."
    )


# ==================================================
# 12. MEMBUAT SUARA NARASI
# ==================================================

EDGE_VOICES = [VOICE, "id-ID-GadisNeural"]
EDGE_ATTEMPTS = 2
EDGE_RETRY_DELAY = float(os.getenv("EDGE_RETRY_DELAY", "6"))


async def _edge_once(voice_name):

    communicate = edge_tts.Communicate(
        narration,
        voice_name,
        rate="+5%",
        volume="+0%"
    )

    await communicate.save(str(audio_path))


def create_voice_edge():
    """
    edge-tts dengan retry dan suara cadangan.
    Return nama suara bila berhasil, None bila gagal.
    """

    for voice_name in EDGE_VOICES:

        for attempt in range(EDGE_ATTEMPTS):

            try:

                asyncio.run(_edge_once(voice_name))

                if (
                    audio_path.exists()
                    and audio_path.stat().st_size > 5000
                ):
                    return voice_name

            except Exception as e:

                print(
                    "edge-tts gagal (" + voice_name + "):",
                    str(e)[:150]
                )

            audio_path.unlink(missing_ok=True)

            time.sleep(
                EDGE_RETRY_DELAY * (attempt + 1)
                + random.uniform(0, 2)
            )

    return None


def create_voice_gtts():
    """Cadangan: Google Translate TTS (pip install gTTS)."""

    try:
        from gtts import gTTS
    except ImportError:
        print("gTTS belum terpasang, dilewati.")
        return False

    try:

        gTTS(text=narration, lang="id").save(
            str(audio_path)
        )

        return (
            audio_path.exists()
            and audio_path.stat().st_size > 5000
        )

    except Exception as e:

        print("gTTS gagal:", str(e)[:150])

        audio_path.unlink(missing_ok=True)

        return False


def create_voice_espeak():
    """Cadangan terakhir: espeak-ng offline (suara robot)."""

    if not shutil.which("espeak-ng"):
        print("espeak-ng belum terpasang, dilewati.")
        return False

    wav_path = OUTPUT / "narration.wav"

    try:

        subprocess.run(
            [
                "espeak-ng",
                "-v", "id",
                "-s", "150",
                "-w", str(wav_path),
                narration
            ],
            capture_output=True,
            check=True
        )

        subprocess.run(
            [
                "ffmpeg", "-y",
                "-i", str(wav_path),
                "-b:a", "160k",
                str(audio_path)
            ],
            capture_output=True,
            check=True
        )

        return audio_path.exists()

    except Exception as e:

        print("espeak-ng gagal:", str(e)[:150])

        return False

    finally:

        wav_path.unlink(missing_ok=True)


def create_voice_gemini():
    """Suara AI dari Gemini TTS. Return True jika berhasil."""

    if not GEMINI_API_KEY:
        return False

    payload = {
        "contents": [{
            "parts": [{
                "text": (
                    "Say in a clear, engaging documentary "
                    "narrator voice: " + narration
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
                "-f", "s16le",
                "-ar", str(rate),
                "-ac", "1",
                "-i", str(pcm_path),
                "-b:a", "160k",
                str(audio_path)
            ],
            capture_output=True,
            check=True
        )

        probe = subprocess.run(
            [
                "ffprobe", "-v", "error",
                "-show_entries", "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(audio_path)
            ],
            capture_output=True,
            text=True,
            check=True
        )

        return float(probe.stdout.strip()) > 2

    except Exception as e:

        print("Konversi audio Gemini gagal:", str(e))

        return False

    finally:

        pcm_path.unlink(missing_ok=True)


print("\nMEMBUAT SUARA NARASI...")

audio_path = OUTPUT / "narration.mp3"

voice_used = ""

if AUDIO_PROVIDER in ("auto", "gemini") and GEMINI_API_KEY:

    if create_voice_gemini():
        voice_used = "Gemini TTS (" + GEMINI_VOICE + ")"

    else:
        audio_path.unlink(missing_ok=True)
        print("Beralih ke edge-tts.")

if not voice_used:

    edge_voice = create_voice_edge()

    if edge_voice:
        voice_used = "edge-tts (" + edge_voice + ")"

if not voice_used:

    print("Mencoba gTTS...")

    if create_voice_gtts():
        voice_used = "gTTS (Google Translate)"

if not voice_used:

    print("Mencoba espeak-ng...")

    if create_voice_espeak():
        voice_used = "espeak-ng (suara robot)"

if not audio_path.exists():
    raise RuntimeError(
        "Audio narasi gagal dibuat."
    )

print("Suara narasi:", voice_used)


# ==================================================
# 13. MENGHITUNG DURASI AUDIO
# ==================================================

def get_duration(path):

    result = subprocess.run(
        [
            "ffprobe",
            "-v", "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(path)
        ],
        capture_output=True,
        text=True,
        check=True
    )

    return float(result.stdout.strip())


duration = get_duration(audio_path)

if duration <= 0:
    raise RuntimeError(
        "Durasi audio tidak valid."
    )

print(
    "Durasi narasi:",
    round(duration, 2),
    "detik"
)


# ==================================================
# 14. MEMBUAT SUBTITLE SRT
# ==================================================

def timestamp(seconds):

    milliseconds = int(
        round(seconds * 1000)
    )

    hours = milliseconds // 3600000

    milliseconds %= 3600000

    minutes = milliseconds // 60000

    milliseconds %= 60000

    seconds_part = milliseconds // 1000

    milliseconds %= 1000

    return (
        f"{hours:02}:"
        f"{minutes:02}:"
        f"{seconds_part:02},"
        f"{milliseconds:03}"
    )


def ass_time(seconds):

    centi = int(round(seconds * 100))

    hours = centi // 360000

    centi %= 360000

    minutes = centi // 6000

    centi %= 6000

    secs = centi // 100

    centi %= 100

    return f"{hours}:{minutes:02}:{secs:02}.{centi:02}"


def create_subtitles(text, total_duration):
    """
    Tulis subtitles.srt (cadangan) dan subtitles.ass.
    File ASS dipakai untuk render karena ukuran font
    dan margin-nya dalam piksel asli (1080x1920),
    sehingga teks tidak raksasa dan tidak terpotong.
    """

    words = text.split()

    if not words:
        raise RuntimeError(
            "Narasi kosong, subtitle tidak dapat dibuat."
        )

    chunks = [
        words[i:i + SUBTITLE_WORDS]
        for i in range(
            0,
            len(words),
            SUBTITLE_WORDS
        )
    ]

    total_words = len(words)

    current = 0

    srt_blocks = []
    ass_lines = []

    for index, chunk in enumerate(
        chunks,
        1
    ):

        start = total_duration * (
            current / total_words
        )

        current += len(chunk)

        end = total_duration * (
            current / total_words
        )

        line = " ".join(chunk)

        srt_blocks.append(
            f"{index}\n"
            f"{timestamp(start)} --> "
            f"{timestamp(end)}\n"
            f"{line}\n"
        )

        ass_lines.append(
            "Dialogue: 0,"
            f"{ass_time(start)},"
            f"{ass_time(end)},"
            "Default,,0,0,0,,"
            + line
        )

    (OUTPUT / "subtitles.srt").write_text(
        "\n".join(srt_blocks),
        encoding="utf-8"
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
        f"Style: Default,DejaVu Sans,{FONT_SIZE},"
        "&H00FFFFFF,&H000000FF,&H00000000,"
        "&H80000000,-1,0,0,0,100,100,0,0,1,"
        f"4,1,2,{SUB_MARGIN_SIDE},"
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


subtitle_path = create_subtitles(
    narration,
    duration
)

print("Subtitle berhasil dibuat.")


# ==================================================
# 15. RENDER ADEGAN GAMBAR
# ==================================================

scene_count = len(images)

scene_duration = duration / scene_count

scene_files = []

UP_W = WIDTH * 2
UP_H = HEIGHT * 2


def motion_expr(kind, frames):
    """
    Return (zoom, x, y) untuk filter zoompan.
    6 gaya gerak: zoom in, zoom out, pan kanan,
    pan kiri, pan bawah, zoom in ke pojok.
    """

    n = max(frames - 1, 1)

    p = f"on/{n}"

    zr = round(ZOOM_MAX - 1.0, 4)

    cx = "iw/2-(iw/zoom/2)"
    cy = "ih/2-(ih/zoom/2)"

    if kind == 0:   # zoom in ke tengah
        return f"1+{zr}*{p}", cx, cy

    if kind == 1:   # zoom out
        return f"{ZOOM_MAX}-{zr}*{p}", cx, cy

    if kind == 2:   # pan kiri ke kanan
        return str(ZOOM_MAX), f"(iw-iw/zoom)*{p}", cy

    if kind == 3:   # pan kanan ke kiri
        return str(ZOOM_MAX), f"(iw-iw/zoom)*(1-{p})", cy

    if kind == 4:   # pan atas ke bawah
        return str(ZOOM_MAX), cx, f"(ih-ih/zoom)*{p}"

    # zoom in menuju pojok kanan atas
    return (
        f"1+{zr}*{p}",
        f"(iw-iw/zoom)*{p}",
        f"(ih-ih/zoom)*(1-{p})"
    )


print("\nMERENDER VISUAL...")

for index, image_path in enumerate(images):

    scene_path = (
        OUTPUT
        / f"scene_render_{index:02}.mp4"
    )

    frames = max(
        1,
        math.ceil(
            scene_duration * FPS
        )
    )

        # Efek gerak bergantian per adegan.
    zoom_expr, x_expr, y_expr = motion_expr(
        index % 6,
        frames
    )

    zoom_filter = (
        "zoompan="
        f"z='{zoom_expr}':"
        f"x='{x_expr}':"
        f"y='{y_expr}':"
        f"d={frames}:s={WIDTH}x{HEIGHT}:fps={FPS}"
    )

    # Gambar diperbesar 2x dulu agar gerakan halus
    # (tidak patah-patah).
    video_filter = (
        f"scale={UP_W}:{UP_H}:"
        "force_original_aspect_ratio=increase,"
        f"crop={UP_W}:{UP_H},"
        + zoom_filter
        + ",setsar=1"
    )

    command = [
        "ffmpeg",
        "-y",

        "-i", str(image_path),

        "-vf", video_filter,

        "-frames:v", str(frames),

        "-an",

        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-crf", "23",

        "-pix_fmt", "yuv420p",
        "-r", str(FPS),

        str(scene_path)
    ]

    subprocess.run(
        command,
        check=True
    )

    scene_files.append(scene_path)

    print(
        "Adegan selesai:",
        index + 1,
        "/",
        scene_count
    )


# ==================================================
# 16. GABUNGKAN ADEGAN
# ==================================================

concat_path = OUTPUT / "concat.txt"

with open(
    concat_path,
    "w",
    encoding="utf-8"
) as f:

    for scene in scene_files:

        path = str(
            scene.resolve()
        ).replace("\\", "/")

        path = path.replace(
            "'",
            "'\\''"
        )

        f.write(
            "file '" + path + "'\n"
        )


merged_path = OUTPUT / "merged.mp4"

subprocess.run(
    [
        "ffmpeg",
        "-y",

        "-f", "concat",
        "-safe", "0",

        "-i", str(concat_path),

        "-c", "copy",

        str(merged_path)
    ],
    check=True
)

print("Semua adegan berhasil digabungkan.")


# ==================================================
# 17. RENDER SUBTITLE DAN AUDIO FINAL
# ==================================================

final_path = OUTPUT / "video.mp4"

subtitle_absolute = str(
    subtitle_path.resolve()
).replace("\\", "/")

subtitle_absolute = subtitle_absolute.replace(
    ":",
    "\\:"
)

subtitle_filter = (
    "ass=filename='"
    + subtitle_absolute
    + "'"
)

print("\nRENDER VIDEO FINAL...")

subprocess.run(
    [
        "ffmpeg",
        "-y",

        "-i", str(merged_path),
        "-i", str(audio_path),

        "-vf", subtitle_filter,

        "-map", "0:v:0",
        "-map", "1:a:0",

        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-crf", "23",

        "-pix_fmt", "yuv420p",
        "-r", str(FPS),

        "-c:a", "aac",
        "-b:a", "160k",

        "-shortest",

        "-movflags", "+faststart",

        str(final_path)
    ],
    check=True
)


# ==================================================
# 18. VALIDASI VIDEO
# ==================================================

check = subprocess.run(
    [
        "ffprobe",
        "-v", "error",

        "-show_entries",
        "stream=codec_type,width,height",

        "-show_entries",
        "format=duration",

        "-of", "json",

        str(final_path)
    ],
    capture_output=True,
    text=True,
    check=True
)

video_info = json.loads(check.stdout)

streams = video_info.get(
    "streams", []
)

video_stream = next(
    (
        s for s in streams
        if s.get("codec_type") == "video"
    ),
    None
)

audio_stream = next(
    (
        s for s in streams
        if s.get("codec_type") == "audio"
    ),
    None
)

if not video_stream:
    raise RuntimeError(
        "Video tidak ditemukan dalam file final."
    )

if not audio_stream:
    raise RuntimeError(
        "Audio tidak ditemukan dalam file final."
    )

if (
    video_stream.get("width") != WIDTH
    or video_stream.get("height") != HEIGHT
):
    raise RuntimeError(
        "Resolusi video tidak sesuai."
    )

final_duration = float(
    video_info.get(
        "format", {}
    ).get(
        "duration", 0
    )
)

if final_duration <= 0:
    raise RuntimeError(
        "Durasi video final tidak valid."
    )

if not final_path.exists():
    raise RuntimeError(
        "File video tidak ditemukan."
    )

if final_path.stat().st_size < 10000:
    raise RuntimeError(
        "Ukuran video terlalu kecil."
    )


# ==================================================
# 19. SELESAI
# ==================================================

print("\n====================================")
print("VIDEO YOUTUBE SHORTS BERHASIL!")
print("====================================")

print("Judul:", title)

print("Visual:", len(images))

print(
    "Durasi:",
    round(final_duration, 2),
    "detik"
)

print(
    "Resolusi:",
    WIDTH,
    "x",
    HEIGHT
)

print("Subtitle: AKTIF")

print("Narasi:", voice_used)

print("Efek zoom: AKTIF")

print("Lisensi: DIPERIKSA")

print("File:", final_path)

print(
    "Kredit:",
    OUTPUT / "visual_credits.txt"
)

print("====================================")
