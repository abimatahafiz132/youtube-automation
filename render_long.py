
import json
import math
import subprocess
import urllib.parse
import urllib.request
import re
import asyncio
from pathlib import Path

import edge_tts

# ==========================================
# KONFIGURASI
# ==========================================

OUTPUT = Path("output")
SCRIPT_FILE = OUTPUT / "long_script.json"
AUDIO_FILE = OUTPUT / "narration_long.mp3"
VISUAL_DIR = OUTPUT / "long_visuals"

VIDEO_FILE = OUTPUT / "video_long.mp4"
SUBTITLE_FILE = OUTPUT / "subtitle_long.srt"

WIDTH = 1920
HEIGHT = 1080
FPS = 30

USER_AGENT = (
    "YouTubeAutomation/1.0 "
    "(educational video project)"
)


# ==========================================
# MENJALANKAN PROSES AUDIO
# ==========================================

def ensure_audio():

    if AUDIO_FILE.exists() and AUDIO_FILE.stat().st_size > 10000:
        print("Audio sudah tersedia.")
        return

    print("Membuat audio narasi panjang...")

    subprocess.run(
        ["python", "generate_long_audio.py"],
        check=True
    )


# ==========================================
# MEMBACA NASKAH
# ==========================================

def load_script():

    with open(
        SCRIPT_FILE,
        "r",
        encoding="utf-8"
    ) as file:

        return json.load(file)


# ==========================================
# MENCARI GAMBAR WIKIMEDIA
# ==========================================

def search_wikimedia(query):

    params = {
        "action": "query",
        "generator": "search",
        "gsrsearch": (
            "filetype:bitmap " + query
        ),
        "gsrnamespace": 6,
        "gsrlimit": 5,
        "prop": "imageinfo",
        "iiprop": "url|extmetadata",
        "iiurlwidth": 1920,
        "format": "json"
    }

    url = (
        "https://commons.wikimedia.org/w/api.php?"
        + urllib.parse.urlencode(params)
    )

    request = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT}
    )

    with urllib.request.urlopen(
        request,
        timeout=60
    ) as response:

        data = json.loads(response.read())

    pages = data.get(
        "query", {}
    ).get("pages", {})

    results = []

    for page in pages.values():

        info = page.get(
            "imageinfo", []
        )

        if not info:
            continue

        image = info[0]

        image_url = image.get("thumburl") or image.get("url")

        if not image_url:
            continue

        metadata = image.get(
            "extmetadata", {}
        )

        license_name = metadata.get(
            "LicenseShortName", {}
        ).get("value", "")

        if not license_name:
            continue

        results.append({
            "url": image_url,
            "title": page.get("title", ""),
            "license": license_name
        })

    return results


# ==========================================
# MENGUNDUH GAMBAR
# ==========================================

def download_image(url, destination):

    request = urllib.request.Request(
        url,
        headers={"User-Agent": USER_AGENT}
    )

    with urllib.request.urlopen(
        request,
        timeout=90
    ) as response:

        content = response.read()

    if len(content) < 10000:
        raise RuntimeError("Gambar terlalu kecil.")

    with open(destination, "wb") as file:
        file.write(content)


def collect_visuals(script):

    VISUAL_DIR.mkdir(
        parents=True,
        exist_ok=True
    )

    images = []
    credits = []
    index = 0

    for chapter in script["chapters"]:

        queries = chapter.get(
            "visual_queries", []
        )

        for query in queries:

            if len(images) >= 24:
                break

            try:

                print("Mencari visual:", query)

                results = search_wikimedia(query)

                if not results:
                    continue

                selected = results[0]

                index += 1

                destination = VISUAL_DIR / (
                    f"visual_{index:03d}.jpg"
                )

                download_image(
                    selected["url"],
                    destination
                )

                images.append(destination)

                credits.append({
                    "file": destination.name,
                    "title": selected["title"],
                    "license": selected["license"],
                    "source": selected["url"]
                })

                print(
                    "Visual berhasil:",
                    destination.name
                )

            except Exception as error:

                print(
                    "Visual gagal:",
                    str(error)
                )

    if len(images) < 3:
        raise RuntimeError(
            "Gambar yang berhasil dikumpulkan "
            "kurang dari 3. Periksa koneksi atau kata kunci."
        )

    with open(
        OUTPUT / "long_visual_credits.json",
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            credits,
            file,
            ensure_ascii=False,
            indent=2
        )

    return images


# ==========================================
# MEMERIKSA DURASI AUDIO
# ==========================================

def get_audio_duration():

    command = [
        "ffprobe",
        "-v", "error",
        "-show_entries", "format=duration",
        "-of", "default=noprint_wrappers=1:nokey=1",
        str(AUDIO_FILE)
    ]

    result = subprocess.run(
        command,
        capture_output=True,
        text=True,
        check=True
    )

    return float(result.stdout.strip())


# ==========================================
# MEMBUAT SUBTITLE SRT
# ==========================================

def format_time(seconds):

    milliseconds = int(
        (seconds - int(seconds)) * 1000
    )

    total = int(seconds)

    hours = total // 3600
    minutes = (total % 3600) // 60
    secs = total % 60

    return (
        f"{hours:02}:"
        f"{minutes:02}:"
        f"{secs:02},"
        f"{milliseconds:03}"
    )


def create_subtitles(script, duration):

    segments = []

    for chapter in script["chapters"]:

        text = chapter.get(
            "narration", ""
        )

        words = text.split()

        for i in range(0, len(words), 12):

            sentence = " ".join(
                words[i:i + 12]
            )

            segments.append(sentence)

    if not segments:
        raise RuntimeError("Subtitle kosong.")

    total_words = sum(
        len(segment.split())
        for segment in segments
    )

    current = 0.0
    subtitle_lines = []

    for number, segment in enumerate(
        segments, start=1
    ):

        word_count = len(segment.split())

        segment_duration = (
            duration * word_count / total_words
        )

        start = current
        end = min(
            duration,
            current + segment_duration
        )

        subtitle_lines.extend([
            str(number),
            f"{format_time(start)} --> {format_time(end)}",
            segment,
            ""
        ])

        current = end

    with open(
        SUBTITLE_FILE,
        "w",
        encoding="utf-8"
    ) as file:

        file.write("\n".join(subtitle_lines))

    print("Subtitle berhasil dibuat.")


# ==========================================
# MEMBUAT SLIDESHOW
# ==========================================

def create_slideshow(images, duration):

    concat_file = OUTPUT / "long_slideshow.txt"

    image_duration = duration / len(images)

    with open(
        concat_file,
        "w",
        encoding="utf-8"
    ) as file:

        for image in images:

            file.write(
                f"file '{image.resolve()}'\n"
            )

            file.write(
                f"duration {image_duration:.4f}\n"
            )

        # Ulangi gambar terakhir untuk concat demuxer
        file.write(
            f"file '{images[-1].resolve()}'\n"
        )

    return concat_file


# ==========================================
# MERENDER VIDEO
# ==========================================

def render_video(images, duration):

    concat_file = create_slideshow(
        images,
        duration
    )

    subtitle_path = str(
        SUBTITLE_FILE.resolve()
    ).replace("\\", "/").replace(":", "\\:")

    video_filter = (
        f"scale={WIDTH}:{HEIGHT}:"
        "force_original_aspect_ratio=increase,"
        f"crop={WIDTH}:{HEIGHT},"
        "setsar=1,"
        "subtitles='"
        + subtitle_path
        + "':force_style='"
        "FontName=Arial,"
        "FontSize=24,"
        "PrimaryColour=&H00FFFFFF,"
        "OutlineColour=&H00000000,"
        "BorderStyle=1,"
        "Outline=2,"
        "Shadow=1,"
        "Alignment=2,"
        "MarginV=55"
        "'"
    )

    command = [
        "ffmpeg",
        "-y",
        "-f", "concat",
        "-safe", "0",
        "-i", str(concat_file),
        "-i", str(AUDIO_FILE),
        "-vf", video_filter,
        "-map", "0:v:0",
        "-map", "1:a:0",
        "-t", str(duration),
        "-r", str(FPS),
        "-c:v", "libx264",
        "-preset", "ultrafast",
        "-crf", "23",
        "-pix_fmt", "yuv420p",
        "-c:a", "aac",
        "-b:a", "192k",
        "-movflags", "+faststart",
        str(VIDEO_FILE)
    ]

    print("Memulai rendering video...")

    subprocess.run(
        command,
        check=True
    )

    print("Video selesai:", VIDEO_FILE)


# ==========================================
# PROGRAM UTAMA
# ==========================================

def main():

    print("=" * 50)
    print("AI YOUTUBE LONG VIDEO RENDERER")
    print("=" * 50)

    OUTPUT.mkdir(exist_ok=True)

    ensure_audio()

    script = load_script()

    duration = get_audio_duration()

    print(
        "Durasi audio:",
        round(duration / 60, 2),
        "menit"
    )

    images = collect_visuals(script)

    create_subtitles(
        script,
        duration
    )

    render_video(
        images,
        duration
    )

    print("=" * 50)
    print("PRODUKSI VIDEO PANJANG SELESAI")
    print("=" * 50)


if __name__ == "__main__":
    main()
