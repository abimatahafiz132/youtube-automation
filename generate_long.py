import os
import re
import json
import time
import urllib.request
import urllib.error
from pathlib import Path

# ==========================================
# KONFIGURASI
# ==========================================

BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()
TOPIC = os.environ.get(
    "VIDEO_TOPIC",
    "Mengapa Bumi Semakin Panas?"
).strip()

DURATION = int(
    os.environ.get("VIDEO_DURATION", "30")
)

OUTPUT_DIR = Path("output")
OUTPUT_FILE = OUTPUT_DIR / "long_script.json"

WORDS_PER_MINUTE = 130

if not API_KEY:
    raise RuntimeError(
        "GEMINI_API_KEY belum tersedia."
    )

if DURATION not in [5, 10, 15, 20, 30]:
    raise ValueError(
        "Durasi harus 5, 10, 15, 20, atau 30 menit."
    )

OUTPUT_DIR.mkdir(exist_ok=True)


# ==========================================
# UTILITAS TEKS & MODEL GEMINI
# ==========================================

def strip_code_fences(raw_text):
    cleaned = raw_text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    return cleaned.strip()


def model_priority(name):
    n = name.lower()
    if "flash-lite" in n:
        return 50
    if "3.1" in n:
        return 10
    if "3" in n:
        return 20
    if "2.5" in n:
        return 30
    if "2.0" in n:
        return 40
    if "1.5" in n:
        return 55
    if "latest" in n:
        return 60
    return 70


def get_gemini_models():
    url = BASE_URL + "/models?pageSize=1000"
    request = urllib.request.Request(
        url,
        headers={"x-goog-api-key": API_KEY}
    )

    with urllib.request.urlopen(
        request,
        timeout=60
    ) as response:
        data = json.loads(response.read().decode("utf-8"))

    available = []

    for model in data.get("models", []):
        methods = model.get(
            "supportedGenerationMethods", []
        )
        name = model.get("name", "").replace("models/", "", 1)

        if (
            "generateContent" in methods
            and "flash" in name.lower()
            and name not in available
        ):
            available.append(name)

    if not available:
        raise RuntimeError(
            "Tidak ditemukan model Gemini Flash "
            "yang mendukung generateContent."
        )

    available.sort(key=model_priority)
    print("Model Flash tersedia:", available)
    return available


# ==========================================
# MENGIRIM PERMINTAAN KE GEMINI
# ==========================================

def ask_gemini(model, prompt):
    url = f"{BASE_URL}/models/{model}:generateContent"

    body = {
        "contents": [
            {
                "parts": [
                    {"text": prompt}
                ]
            }
        ],
        "generationConfig": {
            "temperature": 0.7,
            "maxOutputTokens": 8192,
            "responseMimeType": "application/json"
        }
    }

    request = urllib.request.Request(
        url,
        data=json.dumps(body).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": API_KEY
        },
        method="POST"
    )

    with urllib.request.urlopen(
        request,
        timeout=300
    ) as response:
        result = json.loads(response.read().decode("utf-8"))

    candidates = result.get("candidates", [])

    if not candidates:
        raise RuntimeError(
            "Gemini tidak menghasilkan jawaban. "
            + json.dumps(result)[:1000]
        )

    parts = candidates[0].get(
        "content", {}
    ).get("parts", [])

    text = "".join(
        part.get("text", "")
        for part in parts
    ).strip()

    if not text:
        raise RuntimeError(
            "Jawaban Gemini kosong."
        )

    return json.loads(strip_code_fences(text))


# ==========================================
# MEMBAGI VIDEO MENJADI BAB
# ==========================================

def create_chapter_plan():
    chapter_count = max(
        2,
        (DURATION + 3) // 4
    )

    target_total_words = (
        DURATION * WORDS_PER_MINUTE
    )

    target_per_chapter = (
        target_total_words // chapter_count
    )

    chapters = []

    for i in range(chapter_count):
        chapters.append({
            "chapter_number": i + 1,
            "target_words": target_per_chapter
        })

    return chapters


# ==========================================
# MEMBUAT NASKAH SETIAP BAB
# ==========================================

def generate_chapter(
    models,
    chapter,
    total_chapters
):
    number = chapter["chapter_number"]
    target_words = chapter["target_words"]

    print()
    print("=" * 50)
    print(
        f"Membuat BAB {number}/{total_chapters}"
    )
    print("=" * 50)

    prompt = f"""
Kamu adalah penulis dokumenter YouTube profesional
berbahasa Indonesia.

TOPIK VIDEO:
{TOPIC}

DURASI TOTAL:
{DURATION} menit.

BAB:
{number} dari {total_chapters}.

TARGET NASKAH BAB:
Sekitar {target_words} kata.
Usahakan minimal 90 persen dari target kata.

TUGAS:
Buat satu bab dokumenter yang menarik,
informatif, mendalam, dan mudah dipahami.

KETENTUAN NASKAH:

1. Gunakan bahasa Indonesia natural.
2. Narasi harus cocok dibacakan AI voice.
3. Jangan menulis arahan kamera di dalam narasi.
4. Jangan menggunakan kalimat pembuka berulang.
5. Buat alur yang saling terhubung dengan bab lain.
6. Jelaskan konsep secara bertahap.
7. Gunakan contoh konkret dan analogi.
8. Hindari pengulangan informasi.
9. Jangan mengarang angka, penelitian,
   kutipan, atau sumber ilmiah.
10. Jika suatu fakta tidak pasti, jelaskan
    ketidakpastiannya.
11. Jangan membuat kesimpulan akhir video
    sebelum bab terakhir.
12. Bab terakhir harus memberikan kesimpulan
    dan penutup yang kuat.
13. Jangan menggunakan daftar poin dalam narasi.
    Buat narasi mengalir seperti dokumenter.

ARAHAN VISUAL:

Buat 6 kata kunci pencarian visual
dalam bahasa Inggris yang relevan dengan bab ini.

FORMAT JAWABAN WAJIB JSON:

{{
  "chapter_title": "Judul bab",
  "chapter_summary": "Ringkasan isi bab",
  "narration": "Narasi lengkap bab",
  "visual_queries": [
    "visual search keyword 1",
    "visual search keyword 2",
    "visual search keyword 3",
    "visual search keyword 4",
    "visual search keyword 5",
    "visual search keyword 6"
  ]
}}

Hanya keluarkan JSON valid.
Jangan menambahkan teks di luar JSON.
"""

    last_error = None

    for model in models:
        print(f"Menggunakan model: {model}")

        for attempt in range(2):
            try:
                result = ask_gemini(
                    model,
                    prompt
                )

                narration = str(result.get(
                    "narration", ""
                )).strip()

                if len(narration.split()) < (
                    target_words * 0.70
                ):
                    raise RuntimeError(
                        "Naskah terlalu pendek: "
                        + str(len(narration.split()))
                        + " kata."
                    )

                result["chapter_number"] = number
                result["target_words"] = target_words
                result["actual_words"] = len(
                    narration.split()
                )
                result["chapter_title"] = str(
                    result.get("chapter_title", f"Bab {number}")
                ).strip()
                result["chapter_summary"] = str(
                    result.get("chapter_summary", "")
                ).strip()
                result["narration"] = narration
                result["visual_queries"] = [
                    str(q).strip()
                    for q in result.get("visual_queries", [])[:6]
                    if str(q).strip()
                ]

                print(
                    "Naskah berhasil:",
                    result["actual_words"],
                    "kata."
                )

                return result

            except urllib.error.HTTPError as error:
                detail = error.read().decode("utf-8", errors="replace")
                last_error = RuntimeError(
                    f"HTTP {error.code} ({model}): {detail[:300]}"
                )
                print(
                    f"Percobaan {attempt + 1}/2 gagal pada {model}: HTTP {error.code}"
                )

                if error.code == 404:
                    break

                if error.code not in (429, 500, 502, 503, 504):
                    break

                time.sleep(5 * (attempt + 1))

            except Exception as error:
                last_error = error
                print(
                    f"Percobaan {attempt + 1}/2 gagal pada {model}:",
                    str(error)
                )
                time.sleep(3 * (attempt + 1))

    raise RuntimeError(
        f"Gagal membuat BAB {number}: {last_error}"
    )


# ==========================================
# MENYIMPAN HASIL
# ==========================================

def save_script(script):
    with open(
        OUTPUT_FILE,
        "w",
        encoding="utf-8"
    ) as file:
        json.dump(
            script,
            file,
            ensure_ascii=False,
            indent=2
        )


# ==========================================
# PROGRAM UTAMA
# ==========================================

def main():
    print("=" * 50)
    print("AI YOUTUBE LONG VIDEO SCRIPT GENERATOR")
    print("=" * 50)

    print("Topik:", TOPIC)
    print("Durasi target:", DURATION, "menit")

    models = get_gemini_models()

    chapter_plan = create_chapter_plan()

    script = {
        "title": TOPIC,
        "duration_minutes": DURATION,
        "language": "Indonesian",
        "models_tried": models,
        "chapters": []
    }

    for chapter in chapter_plan:
        result = generate_chapter(
            models,
            chapter,
            len(chapter_plan)
        )

        script["chapters"].append(result)
        save_script(script)

        print(
            "BAB",
            chapter["chapter_number"],
            "tersimpan."
        )

    total_words = sum(
        chapter["actual_words"]
        for chapter in script["chapters"]
    )

    estimated_minutes = round(
        total_words / WORDS_PER_MINUTE,
        1
    )

    script["total_words"] = total_words
    script["estimated_duration_minutes"] = (
        estimated_minutes
    )

    save_script(script)

    print()
    print("=" * 50)
    print("PEMBUATAN NASKAH SELESAI")
    print("=" * 50)

    print("Jumlah bab:", len(script["chapters"]))
    print("Total kata:", total_words)
    print(
        "Estimasi durasi:",
        estimated_minutes,
        "menit"
    )

    print("File:", OUTPUT_FILE)


if __name__ == "__main__":
    main()
