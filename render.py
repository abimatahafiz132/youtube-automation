
import os
import re
import json
import time
import math
import random
import asyncio
import subprocess
import urllib.request
import urllib.parse
from pathlib import Path
from html import unescape

import edge_tts

# ==========================================
# PENGATURAN
# ==========================================

OUTPUT = Path("output")
VISUAL_DIR = OUTPUT / "visuals"

OUTPUT.mkdir(exist_ok=True)
VISUAL_DIR.mkdir(exist_ok=True)

WIDTH = 1080
HEIGHT = 1920
FPS = 30

VOICE = "id-ID-ArdiNeural"

API_URL = "https://commons.wikimedia.org/w/api.php"

USER_AGENT = (
    "ShortsVideoGenerator/1.0 "
    "(educational video project)"
)

MAX_IMAGES = 8

# ==========================================
# CEK PROGRAM
# ==========================================

def check_program(name):

    subprocess.run(
        [name, "-version"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=True
    )


check_program("ffmpeg")
check_program("ffprobe")

# ==========================================
# BACA NASKAH
# ==========================================

script_path = OUTPUT / "script.json"

if not script_path.exists():
    raise FileNotFoundError(
        "output/script.json tidak ditemukan."
    )

with open(script_path, encoding="utf-8") as f:
    data = json.load(f)

title = data["title"].strip()
narration = data["narration"].strip()

queries = data.get("visual_queries", [])

if not title or not narration:
    raise ValueError("Judul atau narasi kosong.")

if not queries:
    raise RuntimeError(
        "visual_queries tidak ditemukan. "
        "Jalankan generate.py versi baru."
    )

print("Judul:", title)
print("Jumlah kata kunci:", len(queries))

# ==========================================
# FUNGSI HTTP
# ==========================================

def get_json(url):

    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT
        }
    )

    for attempt in range(3):

        try:

            with urllib.request.urlopen(
                request, timeout=45
            ) as response:

                return json.loads(response.read())

        except Exception as e:

            print("Koneksi gagal:", str(e))

            if attempt < 2:
                time.sleep(2 ** attempt)

    return {}


def download_file(url, destination):

    request = urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT
        }
    )

    for attempt in range(3):

        try:

            with urllib.request.urlopen(
                request, timeout=60
            ) as response:

                content = response.read()

            if len(content) < 5000:
                raise RuntimeError(
                    "Ukuran gambar terlalu kecil."
                )

            destination.write_bytes(content)

            # Pastikan file benar-benar dapat dibaca FFmpeg.
            subprocess.run(
                [
                    "ffprobe",
                    "-v", "error",
                    "-show_entries", "stream=codec_type",
                    "-of", "default=noprint_wrappers=1",
                    str(destination)
                ],
                capture_output=True,
                check=True
            )

            return True

        except Exception as e:

            print("Gagal mengunduh gambar:", str(e))

            destination.unlink(missing_ok=True)

            if attempt < 2:
                time.sleep(2 ** attempt)

    return False


# ==========================================
# PEMERIKSAAN LISENSI
# ==========================================

def clean_text(value):

    value = unescape(str(value))
    value = re.sub(r"<[^>]+>", "", value)

    return value.strip()


def usable_license(metadata):

    license_name = clean_text(
        metadata.get(
            "LicenseShortName", {}
        ).get("value", "")
    ).lower().strip()

    # Lisensi yang diperbolehkan.
    if license_name in (
        "cc0",
        "public domain",
        "public domain mark"
    ):
        return True

    # Creative Commons Attribution dan
    # Attribution-ShareAlike versi 1 sampai 4.
    pattern = (
        r"^cc by(?:-sa)?\s*[1-4]"
        r"(?:\.\d+)?$"
    )

    return bool(
        re.match(pattern, license_name)
    )


# ==========================================
# CARI GAMBAR WIKIMEDIA COMMONS
# ==========================================

def search_images(query):

    params = {
        "action": "query",
        "generator": "search",
        "gsrsearch": query,
        "gsrnamespace": 6,
        "gsrlimit": 15,
        "prop": "imageinfo",
        "iiprop": "url|extmetadata",
        "iiurlwidth": 1200,
        "format": "json"
    }

    url = (
        API_URL
        + "?"
        + urllib.parse.urlencode(params)
    )

    result = get_json(url)

    return list(
        result.get(
            "query", {}
        ).get("pages", {}).values()
    )


# ==========================================
# DOWNLOAD SEMUA VISUAL
# ==========================================

def collect_visuals():

    for old in VISUAL_DIR.iterdir():

        if old.is_file():
            old.unlink()

    images = []
    credits = []
    seen = set()

    for query in queries:

        if len(images) >= MAX_IMAGES:
            break

        query = str(query).strip()

        if not query:
            continue

        print("\nMencari visual:", query)

        pages = search_images(query)

        if not pages:
            print("Tidak ada hasil pencarian.")
            continue

        random.shuffle(pages)

        found_for_query = False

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

            if not usable_license(metadata):
                continue

            image_url = (
                info.get("thumburl")
                or info.get("url")
            )

            if not image_url or image_url in seen:
                continue

            mime = info.get("mime", "")

            if not mime.startswith("image/"):
                continue

            seen.add(image_url)

            extension = {
                "image/jpeg": ".jpg",
                "image/png": ".png",
                "image/webp": ".webp"
            }.get(mime, ".jpg")

            number = len(images) + 1

            destination = (
                VISUAL_DIR
                / f"scene_{number}{extension}"
            )

            print("Mengunduh:", page.get("title"))

            if not download_file(
                image_url, destination
            ):
                continue

            images.append(destination)

            author = clean_text(
                metadata.get(
                    "Artist", {}
                ).get(
                    "value",
                    "Tidak tercantum"
                )
            )

            license_name = clean_text(
                metadata.get(
                    "LicenseShortName", {}
                ).get(
                    "value",
                    "Tidak tercantum"
                )
            )

            source_url = (
                "https://commons.wikimedia.org/wiki/"
                + urllib.parse.quote(
                    page.get("title", "").replace(" ", "_")
                )
            )

            credits.append({
                "file": page.get("title", ""),
                "author": author,
                "license": license_name,
                "source": source_url
            })

            print("BERHASIL:", destination)

            found_for_query = True
            break

        if not found_for_query:
            print(
                "Tidak menemukan gambar berlisensi "
                "yang sesuai untuk:", query
            )

    # Simpan kredit.
    with open(
        OUTPUT / "visual_credits.txt",
        "w",
        encoding="utf-8"
    ) as f:

        for item in credits:

            f.write(
                "File: " + item["file"] + "\n"
                + "Author: " + item["author"] + "\n"
                + "License: " + item["license"] + "\n"
                + "Source: " + item["source"] + "\n\n"
            )

    return images


# ==========================================
# WAJIB ADA GAMBAR
# ==========================================

print("\nMENCARI GAMBAR GRATIS...")

images = collect_visuals()

print("\nTotal gambar berhasil:", len(images))

if len(images) < 3:

    raise RuntimeError(
        "VISUAL TIDAK CUKUP! Hanya ditemukan "
        + str(len(images))
        + " gambar. Video tidak dibuat agar "
        "tidak menghasilkan layar kosong. "
        "Periksa kata kunci, koneksi, atau lisensi."
    )


# ==========================================
# BUAT SUARA
# ==========================================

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


print("\nMEMBUAT NARASI...")

asyncio.run(create_voice())

audio_path = OUTPUT / "narration.mp3"


# ==========================================
# CEK DURASI AUDIO
# ==========================================

def get_duration(path):

    result = subprocess.run(
        [
            "ffprobe",
            "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            str(path)
        ],
        capture_output=True,
        text=True,
        check=True
    )

    return float(result.stdout.strip())


duration = get_duration(audio_path)

if duration <= 0:
    raise RuntimeError("Durasi audio tidak valid.")

print("Durasi:", round(duration, 2), "detik")


# ==========================================
# SUBTITLE OTOMATIS
# ==========================================

def timestamp(seconds):

    milliseconds = int(round(seconds * 1000))

    hours = milliseconds // 3600000
    milliseconds %= 3600000

    minutes = milliseconds // 60000
    milliseconds %= 60000

    secs = milliseconds // 1000
    milliseconds %= 1000

    return (
        f"{hours:02}:"
        f"{minutes:02}:"
        f"{secs:02},"
        f"{milliseconds:03}"
    )


def create_subtitles(text, total_duration):

    words = text.split()

    # 5 kata maksimal dalam satu subtitle.
    chunks = [
        words[i:i + 5]
        for i in range(0, len(words), 5)
    ]

    total_words = len(words)
    current = 0

    blocks = []

    for index, chunk in enumerate(chunks, 1):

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


# ==========================================
# RENDER ADEGAN GAMBAR
# ==========================================

scene_count = len(images)

scene_duration = duration / scene_count

scene_files = []

print("\nMERENDER ADEGAN...")

for index, image_path in enumerate(images):

    scene_path = (
        OUTPUT / f"scene_render_{index:02}.mp4"
    )

    frames = max(
        1,
        math.ceil(scene_duration * FPS)
    )

    zoom = (
        "zoompan="
        "z='min(zoom+0.0006,1.12)':"
        "x='iw/2-(iw/zoom/2)':"
        "y='ih/2-(ih/zoom/2)':"
        f"d=1:s={WIDTH}x{HEIGHT}:fps={FPS}"
    )

    filters = (
        f"scale={WIDTH}:{HEIGHT}:"
        "force_original_aspect_ratio=increase,"
        f"crop={WIDTH}:{HEIGHT},"
        + zoom
        + ",setsar=1"
    )

    command = [
        "ffmpeg", "-y",
        "-loop", "1",
        "-framerate", str(FPS),
        "-i", str(image_path),
        "-vf", filters,
        "-frames:v", str(frames),
        "-an",
        "-c:v", "libx264",
        "-preset", "ultrafast",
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


# ==========================================
# GABUNGKAN ADEGAN
# ==========================================

concat_path = OUTPUT / "concat.txt"

with open(
    concat_path,
    "w",
    encoding="utf-8"
) as f:

    for scene in scene_files:

        path = scene.resolve()

        path_text = (
            str(path)
            .replace("\\", "/")
            .replace("'", "'\\''")
        )

        f.write(
            "file '" + path_text + "'\n"
        )


merged_path = OUTPUT / "merged.mp4"

subprocess.run(
    [
        "ffmpeg", "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", str(concat_path),
        "-c", "copy",
        str(merged_path)
    ],
    check=True
)


# ==========================================
# RENDER SUBTITLE FINAL
# ==========================================

final_path = OUTPUT / "video.mp4"

subtitle_file = (
    str(subtitle_path.resolve())
    .replace("\\", "/")
    .replace(":", "\\:")
    .replace("'", "\\'")
)

subtitle_filter = (
    "subtitles=filename='"
    + subtitle_file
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
        "ffmpeg", "-y",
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


# ==========================================
# VALIDASI HASIL VIDEO
# ==========================================

check = subprocess.run(
    [
        "ffprobe",
        "-v", "error",
        "-show_entries",
        "stream=codec_type,width,height",
        "-of", "json",
        str(final_path)
    ],
    capture_output=True,
    text=True,
    check=True
)

video_info = json.loads(check.stdout)

video_stream = next(
    (
        s for s in video_info.get("streams", [])
        if s.get("codec_type") == "video"
    ),
    None
)

audio_stream = next(
    (
        s for s in video_info.get("streams", [])
        if s.get("codec_type") == "audio"
    ),
    None
)

if not video_stream or not audio_stream:
    raise RuntimeError(
        "Video final tidak memiliki video atau audio."
    )

if (
    video_stream.get("width") != WIDTH
    or video_stream.get("height") != HEIGHT
):
    raise RuntimeError(
        "Resolusi video final tidak sesuai."
    )


# ==========================================
# SELESAI
# ==========================================

print("\n================================")
print("VIDEO SHORTS BERHASIL DIBUAT!")
print("================================")

print("Judul:", title)
print("Visual:", len(images))
print("Durasi:", round(duration, 2), "detik")
print("Resolusi:", WIDTH, "x", HEIGHT)
print("Subtitle: Aktif")
print("Audio: Aktif")
print("File:", final_path)
print("Kredit:", OUTPUT / "visual_credits.txt")
