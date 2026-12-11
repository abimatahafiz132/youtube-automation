import re
import json
import subprocess
import urllib.parse
import urllib.request
from pathlib import Path

OUTPUT = Path("output")
SCRIPT_FILE = OUTPUT / "long_script.json"
AUDIO_FILE = OUTPUT / "narration_long.mp3"
VISUAL_DIR = OUTPUT / "long_visuals"

VIDEO_FILE = OUTPUT / "video_long.mp4"
SUBTITLE_FILE = OUTPUT / "subtitle_long.srt"

WIDTH = 1920
HEIGHT = 1080
FPS = 30

MAX_IMAGES_PER_CHAPTER = 4
MAX_TOTAL_IMAGES = 36
MAX_SUBTITLE_CHARS = 78
MAX_SUBTITLE_WORDS = 12

USER_AGENT = (
    "YouTubeAutomation/1.0 "
    "(educational video project)"
)


def ensure_audio():
    if AUDIO_FILE.exists() and AUDIO_FILE.stat().st_size > 10000:
        print("Audio sudah tersedia.")
        return

    print("Membuat audio narasi panjang...")
    subprocess.run(
        ["python", "generate_long_audio.py"],
        check=True
    )


def load_script():
    with open(
        SCRIPT_FILE,
        "r",
        encoding="utf-8"
    ) as file:
        return json.load(file)


def search_wikimedia(query):
    params = {
        "action": "query",
        "generator": "search",
        "gsrsearch": "filetype:bitmap " + query,
        "gsrnamespace": 6,
        "gsrlimit": 6,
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
        data = json.loads(response.read().decode("utf-8"))

    pages = data.get("query", {}).get("pages", {})
    results = []

    for page in pages.values():
        info = page.get("imageinfo", [])
        if not info:
            continue

        image = info[0]
        image_url = image.get("thumburl") or image.get("url")
        if not image_url:
            continue

        metadata = image.get("extmetadata", {})
        license_name = metadata.get("LicenseShortName", {}).get("value", "")
        if not license_name:
            continue

        results.append({
            "url": image_url,
            "title": page.get("title", ""),
            "license": license_name
        })

    return results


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


def collect_visuals_with_chapters(script):
    VISUAL_DIR.mkdir(parents=True, exist_ok=True)

    visual_items = []
    credits = []
    index = 0
    seen_urls = set()

    chapters = script.get("chapters", [])

    for ch_idx, chapter in enumerate(chapters):
        if len(visual_items) >= MAX_TOTAL_IMAGES:
            break

        queries = [
            str(q).strip()
            for q in chapter.get("visual_queries", [])
            if str(q).strip()
        ]
        word_count = max(1, len(str(chapter.get("narration", "")).split()))
        chapter_images = []

        for query in queries:
            if len(chapter_images) >= MAX_IMAGES_PER_CHAPTER:
                break
            if len(visual_items) >= MAX_TOTAL_IMAGES:
                break

            try:
                print(f"[Bab {ch_idx + 1}] Mencari visual: {query}")
                results = search_wikimedia(query)

                chosen = None
                for item in results:
                    if item["url"] not in seen_urls:
                        chosen = item
                        break

                if not chosen:
                    continue

                seen_urls.add(chosen["url"])
                index += 1
                destination = VISUAL_DIR / f"visual_{index:03d}.jpg"

                download_image(chosen["url"], destination)

                entry = {
                    "path": destination,
                    "chapter_index": ch_idx,
                    "chapter_words": word_count
                }
                chapter_images.append(entry)
                visual_items.append(entry)

                credits.append({
                    "file": destination.name,
                    "chapter": ch_idx + 1,
                    "title": chosen["title"],
                    "license": chosen["license"],
                    "source": chosen["url"]
                })

                print("Visual berhasil:", destination.name)

            except Exception as error:
                print("Visual gagal:", str(error))

    if len(visual_items) < 3:
        raise RuntimeError(
            "Gambar yang berhasil dikumpulkan "
            "kurang dari 3. Periksa koneksi atau kata kunci."
        )

    # Hitung bobot tiap gambar berdasarkan jumlah kata bab dan jumlah gambar pada bab tersebut
    chapter_img_counts = {}
    for item in visual_items:
        c_idx = item["chapter_index"]
        chapter_img_counts[c_idx] = chapter_img_counts.get(c_idx, 0) + 1

    weights = []
    for item in visual_items:
        c_idx = item["chapter_index"]
        w = item["chapter_words"] / max(1, chapter_img_counts[c_idx])
        weights.append(max(0.1, w))

    with open(
        OUTPUT / "long_visual_credits.json",
        "w",
        encoding="utf-8"
    ) as file:
        json.dump(credits, file, ensure_ascii=False, indent=2)

    return visual_items, weights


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

    dur = float(result.stdout.strip())
    if dur <= 0:
        raise RuntimeError("Durasi audio tidak valid.")
    return dur


def format_time(seconds):
    safe_seconds = max(0.0, float(seconds))
    milliseconds = int(
        round((safe_seconds - int(safe_seconds)) * 1000)
    )
    total = int(safe_seconds)

    if milliseconds >= 1000:
        total += 1
        milliseconds = 0

    hours = total // 3600
    minutes = (total % 3600) // 60
    secs = total % 60

    return (
        f"{hours:02}:"
        f"{minutes:02}:"
        f"{secs:02},"
        f"{milliseconds:03}"
    )


def split_narration_into_lines(narration):
    cleaned = re.sub(r"\s+", " ", narration).strip()
    if not cleaned:
        return []

    # Pecah dulu berdasarkan tanda baca akhir kalimat atau jeda koma panjang
    raw_chunks = re.split(r"(?<=[.!?])\s+|(?<=;)\s+", cleaned)
    lines = []

    for chunk in raw_chunks:
        chunk = chunk.strip()
        if not chunk:
            continue

        if len(chunk) <= MAX_SUBTITLE_CHARS and len(chunk.split()) <= MAX_SUBTITLE_WORDS:
            lines.append(chunk)
            continue

        # Jika masih panjang, pecah di jeda koma atau batas kata wajar
        sub_parts = re.split(r"(?<=,)\s+", chunk)
        current = ""

        for part in sub_parts:
            part = part.strip()
            if not part:
                continue

            words = part.split()
            if len(words) > MAX_SUBTITLE_WORDS:
                if current:
                    lines.append(current.strip())
                    current = ""
                for i in range(0, len(words), MAX_SUBTITLE_WORDS):
                    piece = " ".join(words[i:i + MAX_SUBTITLE_WORDS]).strip()
                    if piece:
                        lines.append(piece)
                continue

            candidate = f"{current} {part}".strip() if current else part
            if len(candidate) <= MAX_SUBTITLE_CHARS and len(candidate.split()) <= MAX_SUBTITLE_WORDS + 2:
                current = candidate
            else:
                if current:
                    lines.append(current.strip())
                current = part

        if current:
            lines.append(current.strip())

    return lines


def create_subtitles(script, duration):
    chapters = script.get("chapters", [])
    chapter_blocks = []

    for chapter in chapters:
        narration = str(chapter.get("narration", "")).strip()
        lines = split_narration_into_lines(narration)
        if lines:
            chapter_blocks.append(lines)

    if not chapter_blocks:
        raise RuntimeError("Subtitle kosong.")

    chapter_word_totals = [
        max(1, sum(len(line.split()) for line in lines))
        for lines in chapter_blocks
    ]
    total_chapter_words = sum(chapter_word_totals)

    current = 0.0
    subtitle_lines = []
    sub_number = 0

    for ch_idx, lines in enumerate(chapter_blocks):
        ch_share = duration * (chapter_word_totals[ch_idx] / total_chapter_words)
        ch_start = current
        ch_end = min(duration, ch_start + ch_share)
        ch_duration = max(0.2, ch_end - ch_start)

        line_word_counts = [max(1, len(line.split())) for line in lines]
        ch_line_words = sum(line_word_counts)

        local_pos = ch_start
        for idx, line in enumerate(lines):
            sub_number += 1
            line_dur = ch_duration * (line_word_counts[idx] / ch_line_words)
            start = min(local_pos, max(0.0, duration - 0.1))
            end = min(duration, max(start + 0.35, local_pos + line_dur))

            subtitle_lines.extend([
                str(sub_number),
                f"{format_time(start)} --> {format_time(end)}",
                line,
                ""
            ])
            local_pos = end

        current = ch_end

    with open(
        SUBTITLE_FILE,
        "w",
        encoding="utf-8"
    ) as file:
        file.write("\n".join(subtitle_lines))

    print(f"Subtitle berhasil dibuat ({sub_number} baris tersinkronisasi).")


def create_slideshow(visual_items, weights, duration):
    concat_file = OUTPUT / "long_slideshow.txt"
    total_weight = sum(weights)

    with open(
        concat_file,
        "w",
        encoding="utf-8"
    ) as file:
        for item, weight in zip(visual_items, weights):
            img_duration = max(1.0, duration * (weight / total_weight))
            resolved_path = str(item["path"].resolve()).replace("'", "'\\''")
            file.write(f"file '{resolved_path}'\n")
            file.write(f"duration {img_duration:.4f}\n")

        last_resolved = str(visual_items[-1]["path"].resolve()).replace("'", "'\\''")
        file.write(f"file '{last_resolved}'\n")

    return concat_file


def render_video(visual_items, weights, duration):
    concat_file = create_slideshow(
        visual_items,
        weights,
        duration
    )

    subtitle_path = (
        str(SUBTITLE_FILE.resolve())
        .replace("\\", "/")
        .replace(":", "\\:")
        .replace("'", "\\'")
    )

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
    subprocess.run(command, check=True)
    print("Video selesai:", VIDEO_FILE)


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

    visual_items, weights = collect_visuals_with_chapters(script)
    create_subtitles(script, duration)
    render_video(visual_items, weights, duration)

    print("=" * 50)
    print("PRODUKSI VIDEO PANJANG SELESAI")
    print("=" * 50)


if __name__ == "__main__":
    main()
