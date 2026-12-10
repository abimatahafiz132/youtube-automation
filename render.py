
import os
import re
import json
import time
import random
import asyncio
import urllib.request
import urllib.parse
import urllib.error
import subprocess
import textwrap
import html
import edge_tts

# ==================================================
# KONFIGURASI
# ==================================================

OUTPUT_DIR = "output"
IMAGE_DIR = os.path.join(OUTPUT_DIR, "images")

VIDEO_WIDTH = 1080
VIDEO_HEIGHT = 1920
FPS = 30

MAX_IMAGES = 6
MIN_IMAGES = 3

API_URL = "https://commons.wikimedia.org/w/api.php"

USER_AGENT = (
    "YouTubeShortsGenerator/3.0 "
    "(https://github.com/abimatahafiz132/youtube-automation)"
)

VOICE = "id-ID-ArdiNeural"

os.makedirs(OUTPUT_DIR, exist_ok=True)
os.makedirs(IMAGE_DIR, exist_ok=True)

LAST_REQUEST_TIME = 0
REQUEST_CACHE = {}

# ==================================================
# UTILITAS
# ==================================================

def log(message):
    print(message, flush=True)


def clean_text(value):
    return re.sub(r"\s+", " ", str(value)).strip()


def run_command(command):
    subprocess.run(
        command,
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=None
    )


def get_duration(filename):

    result = subprocess.run(
        [
            "ffprobe",
            "-v", "error",
            "-show_entries", "format=duration",
            "-of", "default=noprint_wrappers=1:nokey=1",
            filename
        ],
        capture_output=True,
        text=True,
        check=True
    )

    return float(result.stdout.strip())


# ==================================================
# WIKIMEDIA API - ANTI HTTP 429
# ==================================================

def get_json(url):

    global LAST_REQUEST_TIME

    if url in REQUEST_CACHE:
        return REQUEST_CACHE[url]

    for attempt in range(4):

        try:

            elapsed = time.monotonic() - LAST_REQUEST_TIME

            if elapsed < 2:
                time.sleep(2 - elapsed)

            request = urllib.request.Request(
                url,
                headers={
                    "User-Agent": USER_AGENT,
                    "Accept": "application/json"
                }
            )

            LAST_REQUEST_TIME = time.monotonic()

            with urllib.request.urlopen(
                request,
                timeout=45
            ) as response:

                data = json.loads(
                    response.read().decode("utf-8")
                )

                REQUEST_CACHE[url] = data

                return data

        except urllib.error.HTTPError as e:

            if e.code == 429:

                retry = e.headers.get("Retry-After")

                try:
                    wait = float(retry)
                except (TypeError, ValueError):
                    wait = 5 * (2 ** attempt)

                wait = min(wait, 60)

                log(
                    f"HTTP 429. Menunggu {wait} detik..."
                )

                time.sleep(wait)
                continue

            log(f"HTTP Error: {e.code}")
            return {}

        except Exception as e:

            log(f"Koneksi gagal: {e}")

            if attempt < 3:
                time.sleep(3 * (attempt + 1))

    return {}


# ==================================================
# PENCARIAN GAMBAR GRATIS
# ==================================================

def search_images(query):

    log(f"Mencari gambar: {query}")

    params = {
        "action": "query",
        "generator": "search",
        "gsrsearch": "filetype:bitmap " + query,
        "gsrnamespace": 6,
        "gsrlimit": 12,
        "prop": "imageinfo",
        "iiprop": "url|extmetadata",
        "iiurlwidth": 1080,
        "maxlag": 5,
        "format": "json"
    }

    url = API_URL + "?" + urllib.parse.urlencode(params)

    result = get_json(url)

    pages = (
        result.get("query", {})
        .get("pages", {})
    )

    return list(pages.values())


# ==================================================
# PEMERIKSAAN LISENSI
# ==================================================

def get_license(page):

    try:

        info = page["imageinfo"][0]

        metadata = info.get(
            "extmetadata", {}
        )

        license_name = html.unescape(
            metadata.get(
                "LicenseShortName", {}
            ).get("value", "")
        )

        license_lower = license_name.lower()

        allowed = [
            "public domain",
            "cc0",
            "cc by ",
            "cc by-sa",
            "cc by-sa "
        ]

        if not any(
            item in license_lower
            for item in allowed
        ):
            return None

        image_url = (
            info.get("thumburl")
            or info.get("url")
        )

        if not image_url:
            return None

        return {
            "url": image_url,
            "license": license_name,
            "title": page.get("title", "Unknown"),
            "artist": html.unescape(
                metadata.get(
                    "Artist", {}
                ).get("value", "Unknown")
            )
        }

    except Exception:
        return None


# ==================================================
# DOWNLOAD GAMBAR
# ==================================================

def download_image(url, index):

    filename = os.path.join(
        IMAGE_DIR,
        f"visual_{index:02d}.jpg"
    )

    try:

        request = urllib.request.Request(
            url,
            headers={
                "User-Agent": USER_AGENT
            }
        )

        with urllib.request.urlopen(
            request,
            timeout=60
        ) as response:

            content = response.read()

        if len(content) < 5000:
            return None

        with open(filename, "wb") as f:
            f.write(content)

        # Periksa apakah gambar bisa dibaca FFmpeg.
        check = subprocess.run(
            [
                "ffprobe",
                "-v", "error",
                filename
            ],
            capture_output=True
        )

        if check.returncode != 0:
            os.remove(filename)
            return None

        return filename

    except Exception as e:

        log(f"Gagal download gambar: {e}")
        return None


# ==================================================
# MEMBUAT KATA KUNCI VISUAL
# ==================================================

def make_queries(title, narration):

    queries = []

    # Judul utama
    queries.append(title)

    # Ambil beberapa kalimat narasi
    sentences = re.split(
        r"[.!?]+",
        narration
    )

    for sentence in sentences:

        sentence = clean_text(sentence)

        if len(sentence.split()) >= 3:

            queries.append(
                " ".join(sentence.split()[:6])
            )

    # Hilangkan duplikasi
    queries = list(
        dict.fromkeys(queries)
    )

    return queries[:MAX_IMAGES]


# ==================================================
# KUMPULKAN GAMBAR
# ==================================================

def collect_visuals(title, narration):

    log("")
    log("MENCARI GAMBAR GRATIS...")
    log("")

    images = []
    credits = []

    queries = make_queries(
        title,
        narration
    )

    for query in queries:

        if len(images) >= MAX_IMAGES:
            break

        pages = search_images(query)

        candidates = []

        for page in pages:

            license_data = get_license(page)

            if license_data:
                candidates.append(license_data)

        random.shuffle(candidates)

        for candidate in candidates:

            if len(images) >= MAX_IMAGES:
                break

            index = len(images) + 1

            filename = download_image(
                candidate["url"],
                index
            )

            if not filename:
                continue

            images.append(filename)

            credits.append(
                {
                    "file": candidate["title"],
                    "license": candidate["license"],
                    "artist": candidate["artist"]
                }
            )

            log(
                f"Gambar {index} berhasil: "
                f"{candidate['title']}"
            )

            break

    log("")
    log(f"Total gambar berhasil: {len(images)}")

    with open(
        os.path.join(
            OUTPUT_DIR,
            "visual_credits.txt"
        ),
        "w",
        encoding="utf-8"
    ) as f:

        f.write("SUMBER VISUAL VIDEO\n\n")

        for item in credits:

            f.write(
                f"File: {item['file']}\n"
            )

            f.write(
                f"Lisensi: {item['license']}\n"
            )

            f.write(
                f"Pembuat: {item['artist']}\n\n"
            )

    return images


# ==================================================
# TEXT TO SPEECH
# ==================================================

async def create_voice(narration):

    output = os.path.join(
        OUTPUT_DIR,
        "narration.mp3"
    )

    voices = [
        "id-ID-ArdiNeural",
        "id-ID-GadisNeural"
    ]

    for voice_name in voices:

        try:

            log(f"Membuat suara: {voice_name}")

            voice = edge_tts.Communicate(
                narration,
                voice_name,
                rate="+5%",
                volume="+0%"
            )

            await voice.save(output)

            if os.path.exists(output):
                return output

        except Exception as e:

            log(f"Suara gagal: {e}")

    raise RuntimeError(
        "Gagal membuat suara narasi."
    )


# ==================================================
# MEMBUAT SUBTITLE SRT
# ==================================================

def make_subtitles(narration, duration):

    words = narration.split()

    if not words:
        return None

    chunks = [
        words[i:i + 6]
        for i in range(0, len(words), 6)
    ]

    subtitle_duration = duration / len(chunks)

    def timestamp(seconds):

        milliseconds = int(
            (seconds % 1) * 1000
        )

        total = int(seconds)

        hours = total // 3600
        minutes = (total % 3600) // 60
        seconds_int = total % 60

        return (
            f"{hours:02}:"
            f"{minutes:02}:"
            f"{seconds_int:02},"
            f"{milliseconds:03}"
        )

    filename = os.path.join(
        OUTPUT_DIR,
        "subtitles.srt"
    )

    with open(
        filename,
        "w",
        encoding="utf-8"
    ) as f:

        for i, chunk in enumerate(chunks):

            start = i * subtitle_duration
            end = min(
                (i + 1) * subtitle_duration,
                duration
            )

            text = " ".join(chunk)

            f.write(
                f"{i + 1}\n"
                f"{timestamp(start)} --> "
                f"{timestamp(end)}\n"
                f"{text}\n\n"
            )

    return filename


# ==================================================
# MEMBUAT FILE DAFTAR GAMBAR
# ==================================================

def make_image_list(images, duration):

    filename = os.path.join(
        OUTPUT_DIR,
        "images.txt"
    )

    with open(
        filename,
        "w",
        encoding="utf-8"
    ) as f:

        if not images:
            return None

        segment = duration / len(images)

        for image_path in images:

            absolute = os.path.abspath(
                image_path
            )

            absolute = absolute.replace(
                "'", "'\\''"
            )

            f.write(
                f"file '{absolute}'\n"
            )

            f.write(
                f"duration {segment:.3f}\n"
            )

        # Ulang gambar terakhir agar durasi tepat.
        absolute = os.path.abspath(
            images[-1]
        )

        absolute = absolute.replace(
            "'", "'\\''"
        )

        f.write(
            f"file '{absolute}'\n"
        )

    return filename


# ==================================================
# RENDER VIDEO
# ==================================================

def render_video(
    title,
    narration,
    audio,
    images
):

    duration = get_duration(audio)

    log(f"Durasi narasi: {duration:.1f} detik")

    subtitle = make_subtitles(
        narration,
        duration
    )

    title_file = os.path.join(
        OUTPUT_DIR,
        "title.txt"
    )

    with open(
        title_file,
        "w",
        encoding="utf-8"
    ) as f:

        f.write(
            textwrap.fill(
                title,
                width=24
            )
        )

    font = (
        "/usr/share/fonts/truetype/"
        "dejavu/DejaVuSans-Bold.ttf"
    )

    output = os.path.join(
        OUTPUT_DIR,
        "video.mp4"
    )

    # ----------------------------------------------
    # FILTER VISUAL
    # ----------------------------------------------

    draw_title = (
        f"drawtext=fontfile={font}:"
        f"textfile={title_file}:"
        "fontcolor=white:"
        "fontsize=64:"
        "line_spacing=20:"
        "x=(w-text_w)/2:"
        "y=130:"
        "box=1:"
        "boxcolor=0x101b35@0.75:"
        "boxborderw=30"
    )

    if subtitle:

        subtitle_filter = (
            "subtitles="
            + subtitle
            + ":force_style='"
            "FontName=DejaVu Sans,"
            "FontSize=17,"
            "Bold=1,"
            "PrimaryColour=&H00FFFFFF,"
            "OutlineColour=&H00000000,"
            "BorderStyle=1,"
            "Outline=3,"
            "Shadow=1,"
            "Alignment=2,"
            "MarginV=250"
            "'"
        )

        video_filter = (
            "scale=1080:1920:"
            "force_original_aspect_ratio=increase,"
            "crop=1080:1920,"
            + draw_title
            + ","
            + subtitle_filter
            + ","
            "format=yuv420p"
        )

    else:

        video_filter = (
            "scale=1080:1920:"
            "force_original_aspect_ratio=increase,"
            "crop=1080:1920,"
            + draw_title
            + ",format=yuv420p"
        )

    # ----------------------------------------------
    # JIKA GAMBAR TERSEDIA
    # ----------------------------------------------

    if images:

        image_list = make_image_list(
            images,
            duration
        )

        command = [
            "ffmpeg",
            "-y",
            "-f", "concat",
            "-safe", "0",
            "-i", image_list,
            "-i", audio,
            "-vf",
            (
                "scale=1080:1920:"
                "force_original_aspect_ratio=increase,"
                "crop=1080:1920,"
                "zoompan="
                "z='min(zoom+0.0005,1.12)':"
                "d=1:"
                "s=1080x1920:"
                "fps=30,"
                + draw_title
                + ","
                + subtitle_filter
                + ",format=yuv420p"
            ),
            "-map", "0:v:0",
            "-map", "1:a:0",
            "-t", str(duration),
            "-r", "30",
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-crf", "23",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-b:a", "128k",
            "-shortest",
            "-movflags", "+faststart",
            output
        ]

    # ----------------------------------------------
    # JIKA GAMBAR TIDAK TERSEDIA
    # VIDEO TETAP DIBUAT
    # ----------------------------------------------

    else:

        log(
            "Tidak ada gambar. "
            "Menggunakan visual animasi cadangan."
        )

        command = [
            "ffmpeg",
            "-y",
            "-f", "lavfi",
            "-i",
            (
                "color=c=0x101b35:"
                "s=1080x1920:"
                "r=30"
            ),
            "-i", audio,
            "-vf",
            video_filter,
            "-map", "0:v:0",
            "-map", "1:a:0",
            "-t", str(duration),
            "-c:v", "libx264",
            "-preset", "ultrafast",
            "-crf", "23",
            "-pix_fmt", "yuv420p",
            "-c:a", "aac",
            "-b:a", "128k",
            "-shortest",
            "-movflags", "+faststart",
            output
        ]

    log("Mulai merender video...")

    run_command(command)

    if not os.path.exists(output):
        raise RuntimeError(
            "Video tidak berhasil dibuat."
        )

    if os.path.getsize(output) < 10000:
        raise RuntimeError(
            "File video terlalu kecil."
        )

    log("")
    log("VIDEO YOUTUBE SHORTS BERHASIL!")
    log(f"Judul: {title}")
    log(f"Jumlah visual: {len(images)}")
    log(f"Durasi: {duration:.1f} detik")
    log("Resolusi: 1080 x 1920")
    log(f"File: {output}")


# ==================================================
# PROGRAM UTAMA
# ==================================================

def main():

    script_file = os.path.join(
        OUTPUT_DIR,
        "script.json"
    )

    if not os.path.exists(script_file):

        raise RuntimeError(
            "output/script.json tidak ditemukan."
        )

    with open(
        script_file,
        "r",
        encoding="utf-8"
    ) as f:

        data = json.load(f)

    title = clean_text(
        data.get("title", "")
    )

    narration = clean_text(
        data.get("narration", "")
    )

    if not title or not narration:

        raise RuntimeError(
            "Judul atau narasi kosong."
        )

    log("=" * 40)
    log("YOUTUBE SHORTS VIDEO GENERATOR")
    log("=" * 40)

    log(f"Judul: {title}")

    # 1. Buat suara
    audio = asyncio.run(
        create_voice(narration)
    )

    # 2. Cari gambar gratis
    images = collect_visuals(
        title,
        narration
    )

    # 3. Render video
    render_video(
        title,
        narration,
        audio,
        images
    )


if __name__ == "__main__":

    main()
