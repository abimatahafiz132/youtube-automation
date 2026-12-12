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
# 1. KONFIGURASI AUDIO NARASI PANJANG (30+ MENIT)
# ==================================================

OUTPUT = Path("output")
OUTPUT.mkdir(parents=True, exist_ok=True)

SCRIPT_PATH = OUTPUT / "script.json"
AUDIO_PATH = OUTPUT / "narration.mp3"
META_PATH = OUTPUT / "audio_meta.json"

# auto | gemini | edge
AUDIO_PROVIDER = os.getenv("AUDIO_PROVIDER", "auto").lower().strip()

# Pengaturan Edge TTS (bahasa Indonesia)
EDGE_VOICE = os.getenv("EDGE_VOICE", "id-ID-ArdiNeural").strip()
EDGE_BASE_RATE = os.getenv("EDGE_RATE", "-4%").strip()
EDGE_VOLUME = os.getenv("EDGE_VOLUME", "+0%").strip()
EDGE_BASE_PITCH = os.getenv("EDGE_PITCH", "+0Hz").strip()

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

# Jeda antar bagian bab (detik)
PAUSE_BETWEEN_CHAPTERS = float(os.getenv("PAUSE_BETWEEN_CHAPTERS", "0.9"))
# Jeda antar potongan kalimat di dalam satu bab (detik)
PAUSE_BETWEEN_CHUNKS = float(os.getenv("PAUSE_BETWEEN_CHUNKS", "0.28"))
# Maksimal kata per potongan TTS agar intonasi dan artikulasi tetap tajam
MAX_CHUNK_WORDS = int(os.getenv("MAX_CHUNK_WORDS", "55"))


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
# 2. BACA NASKAH & PECAH PER BAB + POTONGAN KALIMAT
# ==================================================

if not SCRIPT_PATH.exists():
    raise FileNotFoundError("File output/script.json tidak ditemukan.")

script_data = json.loads(SCRIPT_PATH.read_text(encoding="utf-8"))
title = str(script_data.get("title", "Cerita Fiksi")).strip()
tone = str(script_data.get("tone", "")).strip()


def split_for_natural_speech(text: str, max_words: int = 55) -> list[str]:
    text = re.sub(r"\s+", " ", str(text or "")).strip()
    if not text:
        return []
    sentences = [s.strip() for s in re.split(r"(?<=[.!?…])\s+", text) if s.strip()]
    chunks = []
    cur = []
    cur_words = 0

    for sent in sentences:
        w_cnt = len(sent.split())
        if cur and (cur_words + w_cnt > max_words):
            chunks.append(" ".join(cur).strip())
            cur = [sent]
            cur_words = w_cnt
        else:
            cur.append(sent)
            cur_words += w_cnt

    if cur:
        chunks.append(" ".join(cur).strip())
    return chunks


chapters = []
raw_scenes = script_data.get("scenes", [])
if isinstance(raw_scenes, list) and raw_scenes:
    for idx, sc in enumerate(raw_scenes, start=1):
        if isinstance(sc, dict):
            nar = str(sc.get("narration", "")).strip()
            if nar:
                chapters.append({
                    "scene": idx,
                    "chapter_title": str(sc.get("chapter_title", f"Bab {idx}")).strip(),
                    "pacing": str(sc.get("pacing", "penasaran")).strip().lower(),
                    "chunks": split_for_natural_speech(nar, MAX_CHUNK_WORDS)
                })

if not chapters:
    full_nar = str(script_data.get("narration", "")).strip()
    if not full_nar:
        raise RuntimeError("Narasi di output/script.json kosong.")
    all_chunks = split_for_natural_speech(full_nar, MAX_CHUNK_WORDS)
    group_size = max(1, len(all_chunks) // 12)
    for i in range(0, len(all_chunks), group_size):
        grp = all_chunks[i:i + group_size]
        chapters.append({
            "scene": len(chapters) + 1,
            "chapter_title": f"Bab {len(chapters) + 1}",
            "pacing": "penasaran",
            "chunks": grp
        })

total_chunks = sum(len(c["chunks"]) for c in chapters)
print(f"Judul cerita   : {title}")
print(f"Jumlah bab     : {len(chapters)}")
print(f"Total potongan : {total_chunks}")


# ==================================================
# 3. PANDUAN INTONASI PER IRAMA BAB
# ==================================================

PACING_PROFILES = {
    "tenang": {
        "gemini_style": "Bacakan dengan suara tenang, jernih, lembut, dan terukur seperti pendongeng berpengalaman.",
        "edge_rate": "-6%",
        "edge_pitch": "-1Hz"
    },
    "penasaran": {
        "gemini_style": "Bacakan dengan artikulasi jelas, nada ingin tahu yang mengalir, dan jeda penekanan yang pas.",
        "edge_rate": "-4%",
        "edge_pitch": "+0Hz"
    },
    "tegang": {
        "gemini_style": "Bacakan dengan fokus, artikulasi tegas, jeda singkat yang membangun ketegangan tanpa berteriak.",
        "edge_rate": "-2%",
        "edge_pitch": "-1Hz"
    },
    "emosional": {
        "gemini_style": "Bacakan dengan penghayatan tulus, hangat, dan penuh emosi yang jelas namun tetap mudah dipahami.",
        "edge_rate": "-5%",
        "edge_pitch": "+0Hz"
    },
    "penutup": {
        "gemini_style": "Bacakan dengan nada mantap, reflektif, jelas, dan memberi kesan tuntas di akhir cerita.",
        "edge_rate": "-5%",
        "edge_pitch": "-1Hz"
    }
}


def get_pacing_profile(pacing: str) -> dict:
    return PACING_PROFILES.get(pacing, PACING_PROFILES["penasaran"])


def offset_percent(base_str: str, override_str: str) -> str:
    # Jika user menyetel EDGE_RATE/EDGE_PITCH secara eksplisit selain default, hormati pengaturan user
    if base_str not in ("-4%", "+0%", "+0Hz"):
        return base_str
    return override_str


# ==================================================
# 4. UTILITAS AUDIO & NORMALISASI LOUDNESS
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
        duration_sec = 0.2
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


def normalize_segment_mp3(src_file: Path, dst_file: Path):
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-i", str(src_file),
            "-af", "highpass=f=70,lowpass=f=12000",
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


def finalize_loudness(raw_merged: Path, final_out: Path):
    subprocess.run(
        [
            "ffmpeg", "-y",
            "-i", str(raw_merged),
            "-af", "loudnorm=I=-16:TP=-1.5:LRA=11",
            "-ac", "1",
            "-ar", "24000",
            "-c:a", "libmp3lame",
            "-b:a", "192k",
            str(final_out)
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
# 5. PROVIDER GEMINI TTS & EDGE TTS
# ==================================================

def gemini_tts_chunk(text: str, style_instruction: str, out_mp3: Path, max_retries: int = 3) -> bool:
    if not GEMINI_API_KEY:
        return False

    mood_line = f" Nuansa cerita: {tone}." if tone else ""
    prompt_text = f"{style_instruction}{mood_line}\n\n{text}"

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
            print(f"      [Gemini TTS HTTP {e.code}] {err_body}")
            if e.code == 403:
                return False
        except Exception as e:
            print(f"      [Gemini TTS gagal percobaan {attempt + 1}] {e}")

        time.sleep(min(30, (2 ** attempt) * 2) + random.uniform(0.2, 1.0))

    return False


async def _edge_save_async(text: str, rate_str: str, pitch_str: str, out_mp3: Path):
    communicate = edge_tts.Communicate(
        text=text,
        voice=EDGE_VOICE,
        rate=rate_str,
        volume=EDGE_VOLUME,
        pitch=pitch_str
    )
    await communicate.save(str(out_mp3))


def edge_tts_chunk(text: str, rate_str: str, pitch_str: str, out_mp3: Path, max_retries: int = 3) -> bool:
    for attempt in range(max_retries):
        try:
            asyncio.run(_edge_save_async(text, rate_str, pitch_str, out_mp3))
            if out_mp3.exists() and get_duration(out_mp3) > 0.2:
                return True
        except Exception as e:
            print(f"      [Edge TTS gagal percobaan {attempt + 1}] {e}")
        time.sleep(1.5 * (attempt + 1))
    return False


# ==================================================
# 6. PROSES AUDIO PER BAB & SATUKAN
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

use_gemini_first = AUDIO_PROVIDER in ("auto", "gemini") and bool(GEMINI_API_KEY)
allow_edge_fallback = AUDIO_PROVIDER in ("auto", "edge")

global_chunk_idx = 0
for c_idx, ch in enumerate(chapters):
    prof = get_pacing_profile(ch["pacing"])
    rate_use = offset_percent(EDGE_BASE_RATE, prof["edge_rate"])
    pitch_use = offset_percent(EDGE_BASE_PITCH, prof["edge_pitch"])

    print(
        f"\nMemproses Bab {c_idx + 1}/{len(chapters)}: {ch['chapter_title']} "
        f"[irama: {ch['pacing']}, {len(ch['chunks'])} bagian]"
    )

    ch_start = current_time
    ch_files = []

    for k_idx, chunk_text in enumerate(ch["chunks"]):
        global_chunk_idx += 1
        raw_file = temp_dir / f"c{global_chunk_idx:04d}_raw.mp3"
        norm_file = temp_dir / f"c{global_chunk_idx:04d}.mp3"

        ok = False
        if use_gemini_first:
            if gemini_tts_chunk(chunk_text, prof["gemini_style"], raw_file):
                ok = True
                used_providers.add(f"Gemini TTS ({GEMINI_VOICE})")
            elif AUDIO_PROVIDER == "gemini":
                raise RuntimeError(f"Gemini TTS gagal pada potongan {global_chunk_idx}.")

        if not ok and allow_edge_fallback:
            if edge_tts_chunk(chunk_text, rate_use, pitch_use, raw_file):
                ok = True
                used_providers.add(f"Edge TTS ({EDGE_VOICE})")

        if not ok:
            raise RuntimeError(f"Gagal membuat suara pada potongan {global_chunk_idx}.")

        normalize_segment_mp3(raw_file, norm_file)
        raw_file.unlink(missing_ok=True)
        seg_dur = get_duration(norm_file)

        ch_files.append(norm_file)
        current_time += seg_dur

        if k_idx < len(ch["chunks"]) - 1 and PAUSE_BETWEEN_CHUNKS > 0:
            p_file = temp_dir / f"p_{global_chunk_idx:04d}.mp3"
            make_silence_mp3(PAUSE_BETWEEN_CHUNKS, p_file)
            ch_files.append(p_file)
            current_time += PAUSE_BETWEEN_CHUNKS

    ch_end = current_time
    scene_timings.append({
        "scene": ch["scene"],
        "chapter_title": ch["chapter_title"],
        "pacing": ch["pacing"],
        "start": round(ch_start, 3),
        "end": round(ch_end, 3),
        "duration": round(max(0.5, ch_end - ch_start), 3)
    })

    sequence_files.extend(ch_files)

    if c_idx < len(chapters) - 1 and PAUSE_BETWEEN_CHAPTERS > 0:
        chap_pause = temp_dir / f"chap_pause_{c_idx + 1:02d}.mp3"
        make_silence_mp3(PAUSE_BETWEEN_CHAPTERS, chap_pause)
        sequence_files.append(chap_pause)
        current_time += PAUSE_BETWEEN_CHAPTERS

raw_merged_mp3 = OUTPUT / "narration_raw.mp3"
concat_mp3_files(sequence_files, raw_merged_mp3)
finalize_loudness(raw_merged_mp3, AUDIO_PATH)
raw_merged_mp3.unlink(missing_ok=True)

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
print(f"File        : {AUDIO_PATH}")
print(f"Metadata    : {META_PATH}")
print(f"Provider    : {', '.join(sorted(used_providers))}")
print(f"Total durasi: {total_duration:.2f} detik ({total_duration / 60:.2f} menit)")
