
import os
import re
import json
import math
import time
import random
import asyncio
import subprocess
import urllib.request
import urllib.parse
import urllib.error
from pathlib import Path
from html import unescape

import edge_tts

# ==================================================
# PENGATURAN
# ==================================================

OUTPUT = Path("output")
VISUAL_DIR = OUTPUT / "visuals"

OUTPUT.mkdir(exist_ok=True)
VISUAL_DIR.mkdir(exist_ok=True)

WIDTH = 1080
HEIGHT = 1920
FPS = 30
MAX_IMAGES = 5

VOICE = "id-ID-ArdiNeural"
COMMONS_API = "https://commons.wikimedia.org/w/api.php"

USER_AGENT = (
    "YouTubeShortsAutomation/1.0 "
    "(educational video generator)"
)

# ==================================================
# CEK FILE DAN PROGRAM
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
            f"{name} belum tersedia di GitHub Actions."
        )

check_program("ffmpeg")
check_program("ffprobe")

script_path = OUTPUT / "script.json"

if not script_path.exists():
    raise FileNotFoundError(
        "output/script.json tidak ditemukan."
    )

with open(script_path, encoding="utf-8") as f:
    data = json.load(f)

title = str(data["title"]).strip()
narration = str(data["narration"]).strip()

if not title or not narration:
    raise ValueError("Judul atau narasi kosong.")

print("Judul:", title)

# ==================================================
# FUNGSI DOWNLOAD DENGAN RETRY
# ==================================================

def download_url(url, destination, timeout=40):

    request = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT}
    )

    for attempt in range(3):
        try:
            with urllib.request.urlopen(
                request, timeout=timeout
            ) as response:
                content = response.read()

            if not content:
                raise RuntimeError("File kosong.")

            destination.write_bytes(content)
            return True

        except Exception as e:
            print("Download gagal:", str(e))

            if attempt < 2:
                time.sleep(2 ** attempt)

    return False


# ==================================================
# PENCARIAN GAMBAR GRATIS WIKIMEDIA COMMONS
# ==================================================

def clean_text(value):
    value = unescape(str(value))
    value = re.sub(r"<[^>]+>", "", value)
    return value.strip()


def search_commons(query, limit=12):

    params = {
        "action": "query",
        "generator": "search",
        "gsrsearch": query,
        "gsrnamespace": 6,
        "gsrlimit": limit,
        "prop": "imageinfo",
        "iiprop": "url|extmetadata",
        "iiurlwidth": 1200,
        "format": "json"
    }

    url = COMMONS_API + "?" + urllib.parse.urlencode(params)

    request = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT}
    )

    try:
        with urllib.request.urlopen(
            request, timeout=45
        ) as response:
            result = json.loads(response.read())

        pages = result.get(
            "query", {}
        ).get("pages", {})

        return list(pages.values())

    except Exception as e:
        print("Pencarian Commons gagal:", str(e))
        return []


def license_is_usable(info):

    metadata = info.get("extmetadata", {})

    license_name = clean_text(
        metadata.get("LicenseShortName", {}).get(
            "value", ""
        )
    ).lower()

    allowed = (
        "cc0",
        "public domain",
        "cc by ",
        "cc by-",
        "cc by-sa",
        "cc by 4",
        "cc by 3",
        "cc by 2",
        "cc by 1"
    )

    return any(
        license_name.startswith(x) or license_name == x
        for x in allowed
    )


def download_visuals():

    # Bersihkan visual lama supaya tidak tertukar.
    for old in VISUAL_DIR.glob("*"):
        if old.is_file():
            old.unlink()

    # Pecah narasi menjadi beberapa bagian.
    sentences = re.split(
        r"(?<=[.!?])\s+",
        narration
    )

    queries = [title]

    for sentence in sentences:
        words = sentence.split()

        if len(words) >= 3:
            queries.append(" ".join(words[:9]))

        if len(queries) >= MAX_IMAGES:
            break

    images = []
    credits = []
    seen = set()

    for query in queries[:MAX_IMAGES]:

        print("\nMencari visual:", query)

        pages = search_commons(query)

        for page in pages:

            if len(images) >= MAX_IMAGES:
                break

            info_list = page.get("imageinfo", [])

            if not info_list:
                continue

            info = info_list[0]

            # Hanya gambar dengan lisensi yang dikenali.
            if not license_is_usable(info):
                continue

            image_url = info.get("thumburl") or info.get("url")

            if not image_url or image_url in seen:
                continue

            mime = info.get("mime", "")

            if not mime.startswith("image/"):
                continue

            seen.add(image_url)

            index = len(images) + 1
            destination = VISUAL_DIR / f"scene_{index}.jpg"

            if not download_url(image_url, destination):
                continue

            if destination.stat().st_size < 5000:
                destination.unlink(missing_ok=True)
                continue

            images.append(destination)

            metadata = info.get("extmetadata", {})

            author = clean_text(
                metadata.get("Artist", {}).get(
                    "value", "Tidak tercantum"
                )
            )

            license_name = clean_text(
                metadata.get("LicenseShortName", {}).get(
                    "value", "Tidak tercantum"
                )
            )

            page_url = page.get(
                "canonicalurl",
                "https://commons.wikimedia.org/wiki/"
                + urllib.parse.quote(page.get("title", ""))
            )

            credits.append({
                "title": page.get("title", ""),
                "author": author,
                "license": license_name,
                "url": page_url
            })

            print("Visual berhasil diunduh:", page.get("title"))

            break

        if len(images) >= MAX_IMAGES:
            break

    # Simpan kredit gambar.
    with open(
        OUTPUT / "visual_credits.txt",
        "w",
        encoding="utf-8"
    ) as f:

        for item in credits:
            f.write(
                f"File: {item['title']}\n"
                f"Author: {item['author']}\n"
                f"License: {item['license']}\n"
                f"Source: {item['url']}\n\n"
            )

    return images


# ==================================================
# BUAT NARASI SUARA
# ==================================================

async def create_voice():

    voice = edge_tts.Communicate(
        narration,
        VOICE,
        rate="+5%",
        volume="+0%"
    )

    await voice.save(str(OUTPUT / "narration.mp3"))


print("\nMembuat suara narasi...")

asyncio.run(create_voice())

audio_path = OUTPUT / "narration.mp3"

# ==================================================
# CEK DURASI AUDIO
# ==================================================

def get_audio_duration(path):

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


duration = get_audio_duration(audio_path)

if duration <= 0:
    raise RuntimeError("Durasi audio tidak valid.")

print("Durasi narasi:", round(duration, 2), "detik")

# ==================================================
# BUAT SUBTITLE OTOMATIS
# ==================================================

def format_srt(seconds):

    milliseconds = int(
        round(seconds * 1000)
    )

    hours = milliseconds // 3600000
    milliseconds %= 3600000

    minutes = milliseconds // 60000
    milliseconds %= 60000

    secs = milliseconds // 1000
    milliseconds %= 1000

    return (
        f"{hours:02}:{minutes:02}:"
        f"{secs:02},{milliseconds:03}"
    )


def make_subtitles(text, total_duration):

    words = text.split()

    # Maksimal 6 kata setiap baris subtitle.
    chunks = [
        words[i:i + 6]
        for i in range(0, len(words), 6)
    ]

    total_words = sum(len(x) for x in chunks)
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
            f"{format_srt(start)} --> "
            f"{format_srt(end)}\n"
            f"{' '.join(chunk)}\n"
        )

    subtitle_path = OUTPUT / "subtitles.srt"

    subtitle_path.write_text(
        "\n".join(blocks),
        encoding="utf-8"
    )

    return subtitle_path


subtitle_path = make_subtitles(
    narration,
    duration
)

# ==================================================
# DOWNLOAD VISUAL
# ==================================================

print("\nMencari gambar gratis...")

images = download_visuals()

if not images:
    print(
        "Tidak ada gambar yang ditemukan. "
        "Menggunakan background cadangan."
    )

# ==================================================
# BUAT ADEGAN VIDEO
# ==================================================

scene_count = max(1, len(images))

scene_duration = duration / scene_count

scene_files = []

for index in range(scene_count):

    scene_path = OUTPUT / f"part_{index:02}.mp4"

    if images:

        image_path = images[index]

        command = [
            "ffmpeg", "-y",
            "-loop", "1",
            "-framerate", str(FPS),
            "-i", str(image_path),
            "-t", str(scene_duration),
            "-vf",
            (
                f"scale={WIDTH}:{HEIGHT}:"
                "force_original_aspect_ratio=increase,"
                f"crop={WIDTH}:{HEIGHT},"
                "zoompan="
                "z='min(zoom+0.0007,1.12)':"
                "x='iw/2-(iw/zoom/2)':"
                "y='ih/2-(ih/zoom/2)':"
                f"d=1:s={WIDTH}x{HEIGHT}:fps={FPS},"
                "setsar=1"
            ),
            "-an",
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-pix_fmt", "yuv420p",
            str(scene_path)
        ]

    else:

        command = [
            "ffmpeg", "-y",
            "-f", "lavfi",
            "-i",
            f"color=c=0x101b35:s={WIDTH}x{HEIGHT}:r={FPS}",
            "-t", str(duration),
            "-an",
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-pix_fmt", "yuv420p",
            str(scene_path)
        ]

    subprocess.run(command, check=True)

    scene_files.append(scene_path)

    print(
        f"Adegan {index + 1}/{scene_count} selesai."
    )

# ==================================================
# GABUNGKAN SEMUA ADEGAN
# ==================================================

concat_file = OUTPUT / "concat.txt"

with open(concat_file, "w", encoding="utf-8") as f:

    for scene in scene_files:
        absolute = scene.resolve()
        safe_path = str(absolute).replace("'", "'\\''")

        f.write(f"file '{safe_path}'\n")


merged_video = OUTPUT / "merged.mp4"

subprocess.run(
    [
        "ffmpeg", "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", str(concat_file),
        "-c", "copy",
        str(merged_video)
    ],
    check=True
)

# ==================================================
# RENDER FINAL + SUBTITLE + AUDIO
# ==================================================

final_video = OUTPUT / "video.mp4"

subtitle_filter = (
    "subtitles="
    + str(subtitle_path.resolve()).replace("\\", "/")
    + ":force_style='"
    "FontName=DejaVu Sans,"
    "FontSize=22,"
    "Bold=1,"
    "PrimaryColour=&H00FFFFFF,"
    "OutlineColour=&H00000000,"
    "BorderStyle=1,"
    "Outline=3,"
    "Shadow=1,"
    "Alignment=2,"
    "MarginV=220"
    "'"
)

final_command = [
    "ffmpeg", "-y",
    "-i", str(merged_video),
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
    str(final_video)
]

subprocess.run(final_command, check=True)

# ==================================================
# SELESAI
# ==================================================

print("\n====================================")
print("VIDEO YOUTUBE SHORTS BERHASIL!")
print("====================================")
print("Judul:", title)
print("Visual:", len(images))
print("Durasi:", round(duration, 2), "detik")
print("Resolusi: 1080 x 1920")
print("Subtitle: Aktif")
print("Suara:", VOICE)
print("File:", final_video)
print("Kredit:", OUTPUT / "visual_credits.txt")
