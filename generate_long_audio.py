import os
import re
import json
import time
import base64
import random
import asyncio
import subprocess
import urllib.error
import urllib.request
from pathlib import Path

import edge_tts

# ==================================================
# 1. PENGATURAN AUDIO NARASI PANJANG
# ==================================================

OUTPUT = Path("output")
OUTPUT.mkdir(parents=True, exist_ok=True)

SCRIPT_PATH = OUTPUT / "script.json"
AUDIO_PATH = OUTPUT / "narration.mp3"
META_PATH = OUTPUT / "audio_meta.json"

# Pilihan provider: auto | gemini | edge
AUDIO_PROVIDER = os.getenv("AUDIO_PROVIDER", "auto").lower().strip()

# Pengaturan Edge TTS (bahasa Indonesia)
EDGE_VOICE = os.getenv("EDGE_VOICE", "id-ID-ArdiNeural").strip()
EDGE_RATE = os.getenv("EDGE_RATE", "+0%").strip()
EDGE_VOLUME = os.getenv("EDGE_VOLUME", "+0%").strip()
EDGE_PITCH = os.getenv("EDGE_PITCH", "+0Hz").strip()

# Pengaturan Gemini TTS
GEMINI_API_KEY = os.getenv("GEMINI_API_KEY", "").strip()
GEMINI_BASE = os.getenv(
    "GEMINI_BASE",
    "https://generativelanguage.googleapis.com/v1beta"
).rstrip("/")
GEMINI_TTS_MODEL = os.getenv(
    "GEMINI_TTS_MODEL",
    "gemini-2.5-flash-preview-tts"
).strip()
GEMINI_VOICE = os.getenv("GEMINI_VOICE", "Charon").strip()
GEMINI_STYLE_PROMPT = os.getenv(
    "GEMINI_STORY_STYLE",
    "Bacakan cerita fiksi berikut dengan suara narator yang jelas, ekspresif, "
    "berpenghayatan sesuai nuansa cerita, dan tidak terburu-buru:"
).strip()

# Jeda antar potongan suara (detik) agar perpindahan antar adegan terasa bernapas
PAUSE_BETWEEN_SCENES = float(os.getenv("PAUSE_BETWEEN_SCENES", "0.45"))


# ==================================================
# 2. CEK FFMPEG & FFPROBE
# ==================================================

def check_binaries():
    for bin_name in ("ffmpeg", "ffprobe"):
        try:
            subprocess.run(
                [bin_name, "-version"],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                check=True
            )
        except Exception:
            raise RuntimeError(f"{bin_name} tidak ditemukan di sistem.")


check_binaries()


# ==================================================
# 3. BACA NASKAH DARI SCRIPT.JSON
# ==================================================

if not SCRIPT_PATH.exists():
    raise FileNotFoundError("File output/script.json tidak ditemukan.")

script_data = json.loads(SCRIPT_PATH.read_text(encoding="utf-8"))
title = str(script_data.get("title", "Cerita Fiksi")).strip()
tone = str(script_data.get("tone", "")).strip()

raw_scenes = script_data.get("scenes", [])
segments = []

if isinstance(raw_scenes, list) and raw_scenes:
    for idx, item in enumerate(raw_scenes, start=1):
        if isinstance(item, dict):
            text = re.sub(r"\s+", " ", str(item.get("narration", "")).strip())
            if text:
                segments.append({
                    "scene": idx,
                    "chapter_title": str(item.get("chapter_title", f"Bagian {idx}")).strip(),
                    "text": text
                })

if not segments:
    full_narration = re.sub(r"\s+", " ", str(script_data.get("narration", "")).strip())
    if not full_narration:
        raise RuntimeError("Narasi cerita di output/script.json kosong.")

    # Pecah narasi panjang menjadi beberapa bagian agar proses TTS lebih stabil
    sentences = [s.strip() for s in re.split(r"(?<=[.!?])\s+", full_narration) if s.strip()]
    chunk_size = 4
    for i in range(0, len(sentences), chunk_size):
        block = " ".join(sentences[i:i + chunk_size]).strip()
        if block:
            segments.append({
                "scene": len(segments) + 1,
                "chapter_title": f"Bagian {len(segments) + 1}",
                "text": block
            })

print(f"Judul cerita : {title}")
print(f"Jumlah bagian: {len(segments)}")


# ==================================================
# 4. UTILITAS AUDIO & DURASI
# ==================================================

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


def make_silence_mp3(duration_sec: float, out_file: Path):
    if duration_sec <= 0.02:
        duration_sec = 0.25
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "lavfi",
            "-i", "anullsrc=r=24000:cl=mono",
            "-t", f"{duration_sec:.3f}",
            "-c:a", "libmp3lame",
            "-b:a", "192k",
            str(out_file)
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=True
    )


def normalize_to_mp3(src_file: Path, dst_file: Path):
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-i", str(src_file),
            "-ac", "1",
            "-ar", "24000",
            "-c:a", "libmp3lame",
            "-b:a", "192k",
            str(dst_file)
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=True
    )


def concat_mp3_files(mp3_list: list[Path], out_file: Path):
    list_file = OUTPUT / "audio_concat.txt"
    with open(list_file, "w", encoding="utf-8") as f:
        for p in mp3_list:
            resolved = str(p.resolve()).replace("\\", "/").replace("'", "'\\''")
            f.write(f"file '{resolved}'\n")

    subprocess.run(
        [
            "ffmpeg", "-y",
            "-f", "concat", "-safe", "0",
            "-i", str(list_file),
            "-c:a", "libmp3lame",
            "-b:a", "192k",
            str(out_file)
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        check=True
    )
    list_file.unlink(missing_ok=True)


# ==================================================
# 5. PROVIDER GEMINI TTS
# ==================================================

def gemini_tts_segment(text: str, out_mp3: Path, max_retries: int = 3) -> bool:
    if not GEMINI_API_KEY:
        return False

    style_note = f"{GEMINI_STYLE_PROMPT} (Nuansa: {tone})" if tone else GEMINI_STYLE_PROMPT
    prompt_text = f"{style_note}\n\n{text}"

    payload = {
        "contents": [{
            "parts": [{"text": prompt_text}]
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

    url = f"{GEMINI_BASE}/models/{GEMINI_TTS_MODEL}:generateContent"

    for attempt in range(max_retries):
        try:
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "x-goog-api-key": GEMINI_API_KEY
                },
                method="POST"
            )
            with urllib.request.urlopen(req, timeout=180) as resp:
                result = json.loads(resp.read().decode("utf-8"))

            pcm_bytes = None
            mime_type = ""
            for cand in result.get("candidates", []):
                parts = cand.get("content", {}).get("parts", [])
                for part in parts:
                    inline = part.get("inlineData") or part.get("inline_data")
                    if inline and inline.get("data"):
                        pcm_bytes = base64.b64decode(inline["data"])
                        mime_type = inline.get("mimeType") or inline.get("mime_type") or ""
                        break
                if pcm_bytes:
                    break

            if not pcm_bytes or len(pcm_bytes) < 2000:
                raise ValueError("Data PCM kosong atau terlalu kecil.")

            sample_rate = 24000
            m = re.search(r"rate=(\d+)", mime_type)
            if m:
                sample_rate = int(m.group(1))

            pcm_tmp = out_mp3.with_suffix(".pcm")
            pcm_tmp.write_bytes(pcm_bytes)
            try:
                subprocess.run(
                    [
                        "ffmpeg", "-y",
                        "-f", "s16le",
                        "-ar", str(sample_rate),
                        "-ac", "1",
                        "-i", str(pcm_tmp),
                        "-c:a", "libmp3lame",
                        "-b:a", "192k",
                        str(out_mp3)
                    ],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    check=True
                )
            finally:
                pcm_tmp.unlink(missing_ok=True)

            if out_mp3.exists() and get_duration(out_mp3) > 0.2:
                return True

        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="replace")[:300]
            print(f"    [Gemini TTS HTTP {e.code}] {err_body}")
            if e.code == 403:
                return False
        except Exception as e:
            print(f"    [Gemini TTS gagal percobaan {attempt + 1}] {e}")

        sleep_sec = min(30, (2 ** attempt) * 2) + random.uniform(0.2, 1.0)
        time.sleep(sleep_sec)

    return False


# ==================================================
# 6. PROVIDER EDGE TTS
# ==================================================

async def _edge_save_async(text: str, out_mp3: Path):
    communicate = edge_tts.Communicate(
        text=text,
        voice=EDGE_VOICE,
        rate=EDGE_RATE,
        volume=EDGE_VOLUME,
        pitch=EDGE_PITCH
    )
    await communicate.save(str(out_mp3))


def edge_tts_segment(text: str, out_mp3: Path, max_retries: int = 3) -> bool:
    for attempt in range(max_retries):
        try:
            asyncio.run(_edge_save_async(text, out_mp3))
            if out_mp3.exists() and get_duration(out_mp3) > 0.2:
                return True
        except Exception as e:
            print(f"    [Edge TTS gagal percobaan {attempt + 1}] {e}")
        time.sleep(1.5 * (attempt + 1))
    return False


# ==================================================
# 7. GENERATE PER BAGIAN & GABUNGKAN
# ==================================================

temp_dir = OUTPUT / "audio_parts"
temp_dir.mkdir(parents=True, exist_ok=True)
for old in temp_dir.iterdir():
    if old.is_file():
        old.unlink()

sequence_files = []
scene_timings = []
current_time = 0.0
used_providers = set()
gemini_disabled = False

use_gemini_first = AUDIO_PROVIDER in ("auto", "gemini") and bool(GEMINI_API_KEY)
allow_edge_fallback = AUDIO_PROVIDER in ("auto", "edge")

for idx, seg in enumerate(segments):
    part_raw = temp_dir / f"part_{idx + 1:02d}_raw.mp3"
    part_norm = temp_dir / f"part_{idx + 1:02d}.mp3"

    print(f"Membuat suara bagian {idx + 1}/{len(segments)}: {seg['chapter_title']}")
    ok = False

    if use_gemini_first and not gemini_disabled:
        if gemini_tts_segment(seg["text"], part_raw):
            ok = True
            used_providers.add(f"Gemini TTS ({GEMINI_VOICE})")
        else:
            if AUDIO_PROVIDER == "gemini":
                raise RuntimeError(f"Gemini TTS gagal pada bagian {idx + 1}.")
            print("    Beralih ke Edge TTS untuk bagian ini...")

    if not ok and allow_edge_fallback:
        if edge_tts_segment(seg["text"], part_raw):
            ok = True
            used_providers.add(f"Edge TTS ({EDGE_VOICE})")

    if not ok:
        raise RuntimeError(f"Gagal membuat audio narasi untuk bagian {idx + 1}.")

    normalize_to_mp3(part_raw, part_norm)
    part_raw.unlink(missing_ok=True)

    seg_dur = get_duration(part_norm)
    start_t = current_time
    end_t = start_t + seg_dur

    sequence_files.append(part_norm)
    scene_timings.append({
        "scene": seg["scene"],
        "chapter_title": seg["chapter_title"],
        "start": round(start_t, 3),
        "end": round(end_t, 3),
        "duration": round(seg_dur, 3)
    })

    current_time = end_t

    # Tambahkan jeda hening antar bagian (kecuali setelah bagian terakhir)
    if idx < len(segments) - 1 and PAUSE_BETWEEN_SCENES > 0:
        pause_file = temp_dir / f"pause_{idx + 1:02d}.mp3"
        make_silence_mp3(PAUSE_BETWEEN_SCENES, pause_file)
        sequence_files.append(pause_file)
        current_time += PAUSE_BETWEEN_SCENES

concat_mp3_files(sequence_files, AUDIO_PATH)

total_duration = get_duration(AUDIO_PATH)
if total_duration <= 1.0:
    raise RuntimeError("Durasi audio gabungan tidak valid.")

meta_payload = {
    "title": title,
    "audio_file": str(AUDIO_PATH),
    "providers_used": sorted(used_providers),
    "total_duration": round(total_duration, 3),
    "scenes": scene_timings
}
META_PATH.write_text(
    json.dumps(meta_payload, ensure_ascii=False, indent=2),
    encoding="utf-8"
)

print("\nAUDIO NARASI PANJANG BERHASIL DIBUAT!")
print(f"File       : {AUDIO_PATH}")
print(f"Metadata   : {META_PATH}")
print(f"Provider   : {', '.join(sorted(used_providers))}")
print(f"Total durasi: {total_duration:.2f} detik ({total_duration / 60:.2f} menit)")
