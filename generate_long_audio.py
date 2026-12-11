import os
import json
import asyncio
from pathlib import Path

import edge_tts

OUTPUT_DIR = Path("output")
SCRIPT_FILE = OUTPUT_DIR / "long_script.json"
AUDIO_FILE = OUTPUT_DIR / "narration_long.mp3"

VOICE = os.environ.get(
    "TTS_VOICE",
    "id-ID-ArdiNeural"
).strip()

RATE = os.environ.get(
    "TTS_RATE",
    "+0%"
).strip()


def build_narration_text(script_data):
    chapters = script_data.get("chapters", [])
    parts = []

    for chapter in chapters:
        narration = str(chapter.get("narration", "")).strip()
        if narration:
            parts.append(narration)

    return "\n\n".join(parts).strip()


async def text_to_speech(text, output_path):
    communicate = edge_tts.Communicate(
        text=text,
        voice=VOICE,
        rate=RATE
    )
    await communicate.save(str(output_path))


def main():
    print("=" * 50)
    print("AI YOUTUBE LONG AUDIO GENERATOR")
    print("=" * 50)

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    if not SCRIPT_FILE.exists():
        raise FileNotFoundError(
            f"File naskah tidak ditemukan: {SCRIPT_FILE}"
        )

    with open(SCRIPT_FILE, "r", encoding="utf-8") as file:
        script_data = json.load(file)

    full_text = build_narration_text(script_data)
    if not full_text:
        raise RuntimeError(
            "Teks narasi di long_script.json kosong."
        )

    print("Suara TTS:", VOICE)
    print("Kecepatan:", RATE)
    print("Total kata narasi:", len(full_text.split()))
    print("Menghasilkan file audio:", AUDIO_FILE)

    asyncio.run(text_to_speech(full_text, AUDIO_FILE))

    if not AUDIO_FILE.exists() or AUDIO_FILE.stat().st_size == 0:
        raise RuntimeError(
            "Gagal membuat file audio narration_long.mp3."
        )

    print(
        "Audio berhasil dibuat:",
        AUDIO_FILE,
        f"({AUDIO_FILE.stat().st_size} bytes)"
    )


if __name__ == "__main__":
    main()
