import os
import re
import json
import time
import math
import shutil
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
MIN_INTERVAL = 2.5      # jeda minimal antar request (detik)
MAX_RETRIES = 5         # percobaan ulang per request
COMMONS_MAX_FAILS = 3   # setelah gagal sebanyak ini, lewati Commons

# Efek zoom
ZOOM_MAX = 1.12

# Subtitle
SUBTITLE_WORDS = 5

# Warna dan tampilan subtitle
FONT_SIZE = 19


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

_last_request = 0.0


def throttle():

    global _last_request

    wait = MIN_INTERVAL - (
        time.time() - _last_request
    )

    if wait > 0:
        time.sleep(wait)

    _last_request = time.time()


def http_fetch(url, headers=None, timeout=60):
    """
    Ambil isi URL sebagai bytes.
    Mengulang otomatis saat 429/5xx dan menghormati
    header Retry-After. Return None jika semua gagal.
    """

    request_headers = {
        "User-Agent": USER_AGENT
    }

    if headers:
        request_headers.update(headers)

    for attempt in range(MAX_RETRIES):

        throttle()

        try:

            request = urllib.request.Request(
                url,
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
                    MAX_RETRIES, ")"
                )

                time.sleep(delay)

                continue

            print("HTTP error:", e.code)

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

async def create_voice():

    voice = edge_tts.Communicate(
        narration,
        VOICE,
        rate="+5%",
        volume="+0%"
    )

    await voice.save(
        str(OUTPUT / "narration.mp3")
    )


print("\nMEMBUAT SUARA NARASI...")

asyncio.run(create_voice())

audio_path = OUTPUT / "narration.mp3"

if not audio_path.exists():
    raise RuntimeError(
        "Audio narasi gagal dibuat."
    )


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


def create_subtitles(text, total_duration):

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

    blocks = []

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

        blocks.append(
            f"{index}\n"
            f"{timestamp(start)} --> "
            f"{timestamp(end)}\n"
            f"{' '.join(chunk)}\n"
        )

    path = OUTPUT / "subtitles.srt"

    path.write_text(
        "\n".join(blocks),
        encoding="utf-8"
    )

    return path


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

    # Efek zoom perlahan.
    zoom_filter = (
        "zoompan="
        f"z='min(zoom+0.0007,{ZOOM_MAX})':"
        "x='iw/2-(iw/zoom/2)':"
        "y='ih/2-(ih/zoom/2)':"
        f"d=1:s={WIDTH}x{HEIGHT}:fps={FPS}"
    )

    video_filter = (
        f"scale={WIDTH}:{HEIGHT}:"
        "force_original_aspect_ratio=increase,"
        f"crop={WIDTH}:{HEIGHT},"
        + zoom_filter
        + ",setsar=1"
    )

    command = [
        "ffmpeg",
        "-y",

        "-loop", "1",
        "-framerate", str(FPS),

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
    "subtitles=filename='"
    + subtitle_absolute
    + "':force_style='"
    "FontName=DejaVu Sans,"
    f"FontSize={FONT_SIZE},"
    "Bold=1,"
    "PrimaryColour=&H00FFFFFF,"
    "OutlineColour=&H00000000,"
    "BorderStyle=1,"
    "Outline=2,"
    "Shadow=1,"
    "Alignment=2,"
    "MarginV=180"
    "'"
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

print("Narasi:", VOICE)

print("Efek zoom: AKTIF")

print("Lisensi: DIPERIKSA")

print("File:", final_path)

print(
    "Kredit:",
    OUTPUT / "visual_credits.txt"
)

print("====================================")
