
import os
import re
import json
import time
import math
import asyncio
import random
import subprocess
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

OUTPUT.mkdir(exist_ok=True)
VISUAL_DIR.mkdir(exist_ok=True)

WIDTH = 1080
HEIGHT = 1920
FPS = 30

VOICE = "id-ID-ArdiNeural"

MAX_IMAGES = 8
MIN_IMAGES = 3

API_URL = "https://commons.wikimedia.org/w/api.php"

USER_AGENT = (
    "YouTubeShortsGenerator/2.0 "
    "(educational video project)"
)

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
# 4. FUNGSI HTTP
# ==================================================

def get_json(url):

    for attempt in range(4):

        try:

            request = urllib.request.Request(
                url,
                headers={
                    "User-Agent": USER_AGENT
                }
            )

            with urllib.request.urlopen(
                request,
                timeout=45
            ) as response:

                return json.loads(
                    response.read().decode("utf-8")
                )

        except Exception as e:

            print(
                "Koneksi gagal:",
                str(e)
            )

            if attempt < 3:
                time.sleep(2 ** attempt)

    return {}


def download_file(url, destination):

    for attempt in range(3):

        try:

            request = urllib.request.Request(
                url,
                headers={
                    "User-Agent": USER_AGENT
                }
            )

            with urllib.request.urlopen(
                request,
                timeout=90
            ) as response:

                content = response.read()

            if len(content) < 5000:
                raise RuntimeError(
                    "File gambar terlalu kecil."
                )

            destination.write_bytes(content)

            # Periksa gambar menggunakan FFprobe.
            subprocess.run(
                [
                    "ffprobe",
                    "-v", "error",
                    "-show_entries",
                    "stream=codec_type,width,height",
                    "-of", "json",
                    str(destination)
                ],
                capture_output=True,
                check=True
            )

            return True

        except Exception as e:

            print(
                "Download gagal:",
                str(e)
            )

            destination.unlink(
                missing_ok=True
            )

            if attempt < 2:
                time.sleep(2 ** attempt)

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

    query = query.strip()

    words = query.split()

    variants = [
        query,
        query.replace(" aerial", ""),
        " ".join(words[:7]),
        " ".join(words[:5]),
        " ".join(words[:3])
    ]

    # Hilangkan duplikat.
    result = []

    for item in variants:

        item = item.strip()

        if item and item not in result:
            result.append(item)

    return result


# ==================================================
# 8. PENCARIAN WIKIMEDIA COMMONS
# ==================================================

def search_images(query):

    params = {
        "action": "query",
        "list": "search",
        "srsearch": query,
        "srnamespace": 6,
        "srlimit": 30,
        "format": "json"
    }

    url = (
        API_URL
        + "?"
        + urllib.parse.urlencode(params)
    )

    result = get_json(url)

    search_results = (
        result.get("query", {})
        .get("search", [])
    )

    if not search_results:
        return []

    page_ids = [
        str(item["pageid"])
        for item in search_results
        if item.get("pageid")
    ]

    if not page_ids:
        return []

    image_params = {
        "action": "query",
        "pageids": "|".join(page_ids),
        "prop": "imageinfo",
        "iiprop": "url|extmetadata",
        "iiurlwidth": 1200,
        "format": "json"
    }

    image_url = (
        API_URL
        + "?"
        + urllib.parse.urlencode(image_params)
    )

    image_result = get_json(image_url)

    pages = list(
        image_result.get(
            "query", {}
        ).get(
            "pages", {}
        ).values()
    )

    return pages


# ==================================================
# 9. MENGUMPULKAN GAMBAR
# ==================================================

def collect_visuals():

    # Hapus gambar lama.
    for old in VISUAL_DIR.iterdir():

        if old.is_file():
            old.unlink()

    images = []
    credits = []
    seen = set()

    for original_query in queries:

        if len(images) >= MAX_IMAGES:
            break

        print(
            "\nMencari visual:",
            original_query
        )

        found_for_query = False

        for query in make_variants(
            original_query
        ):

            print(
                "Kata kunci:",
                query
            )

            pages = search_images(query)

            print(
                "Hasil ditemukan:",
                len(pages)
            )

            if not pages:
                continue

            random.shuffle(pages)

            for page in pages:

                if len(images) >= MAX_IMAGES:
                    break

                image_info = page.get(
                    "imageinfo", []
                )

                if not image_info:
                    continue

                info = image_info[0]

                metadata = info.get(
                    "extmetadata", {}
                )

                license_name = clean_text(
                    metadata.get(
                        "LicenseShortName", {}
                    ).get(
                        "value",
                        "Tidak diketahui"
                    )
                )

                print(
                    "Lisensi:",
                    license_name
                )

                # Jangan gunakan lisensi
                # yang tidak dikenal.
                if not usable_license(metadata):

                    print(
                        "Lisensi tidak memenuhi syarat."
                    )

                    continue

                image_url = (
                    info.get("thumburl")
                    or info.get("url")
                )

                if (
                    not image_url
                    or image_url in seen
                ):
                    continue

                mime = info.get("mime", "")

                if not mime.startswith("image/"):
                    continue

                number = len(images) + 1

                destination = (
                    VISUAL_DIR
                    / f"scene_{number}.jpg"
                )

                print(
                    "Mengunduh:",
                    page.get("title")
                )

                if not download_file(
                    image_url,
                    destination
                ):
                    continue

                seen.add(image_url)

                images.append(destination)

                author = clean_text(
                    metadata.get(
                        "Artist", {}
                    ).get(
                        "value",
                        "Tidak tercantum"
                    )
                )

                source_url = (
                    "https://commons.wikimedia.org/wiki/"
                    + urllib.parse.quote(
                        page.get(
                            "title", ""
                        ).replace(" ", "_")
                    )
                )

                credits.append({
                    "file": page.get(
                        "title", ""
                    ),
                    "author": author,
                    "license": license_name,
                    "source": source_url
                })

                print(
                    "BERHASIL:",
                    destination
                )

                found_for_query = True

                # Satu gambar per kata kunci.
                break

            if found_for_query:
                break

        if not found_for_query:

            print(
                "Gambar tidak ditemukan:",
                original_query
            )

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
# 10. CARI GAMBAR GRATIS
# ==================================================

print("\nMENCARI GAMBAR GRATIS...")

images = collect_visuals()

print(
    "\nTOTAL GAMBAR BERHASIL:",
    len(images)
)

if len(images) < MIN_IMAGES:

    raise RuntimeError(
        "VISUAL TIDAK CUKUP! "
        "Ditemukan hanya "
        + str(len(images))
        + " gambar. "
        "Periksa kata kunci, koneksi, "
        "dan lisensi Wikimedia Commons."
    )


# ==================================================
# 11. MEMBUAT SUARA NARASI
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
# 12. MENGHITUNG DURASI AUDIO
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
# 13. MEMBUAT SUBTITLE SRT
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
# 14. RENDER ADEGAN GAMBAR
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
        "z='min(zoom+0.0007,1.12)':"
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
# 15. GABUNGKAN ADEGAN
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
# 16. RENDER SUBTITLE DAN AUDIO FINAL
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
    "FontSize=19,"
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
# 17. VALIDASI VIDEO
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
# 18. SELESAI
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
