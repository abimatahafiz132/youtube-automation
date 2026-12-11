
import os
import json
import time
import urllib.request
import urllib.error
from pathlib import Path

# ==========================================
# KONFIGURASI
# ==========================================

API_KEY = os.environ.get("GEMINI_API_KEY")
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
# MEMILIH MODEL GEMINI
# ==========================================

def get_gemini_model():

    url = (
        "https://generativelanguage.googleapis.com/"
        "v1beta/models?key=" + API_KEY
    )

    request = urllib.request.Request(
        url,
        headers={"Content-Type": "application/json"}
    )

    with urllib.request.urlopen(
        request,
        timeout=60
    ) as response:

        data = json.loads(response.read())

    available = []

    for model in data.get("models", []):

        methods = model.get(
            "supportedGenerationMethods", []
        )

        name = model.get("name", "")

        if (
            "generateContent" in methods
            and "flash" in name.lower()
        ):
            available.append(name.replace("models/", ""))

    if not available:
        raise RuntimeError(
            "Tidak ditemukan model Gemini Flash "
            "yang mendukung generateContent."
        )

    preferred = [
        "gemini-2.5-flash",
        "gemini-2.0-flash",
        "gemini-1.5-flash"
    ]

    for model in preferred:
        if model in available:
            print("Model terpilih:", model)
            return model

    print("Model terpilih:", available[0])
    return available[0]


# ==========================================
# MENGIRIM PERMINTAAN KE GEMINI
# ==========================================

def ask_gemini(model, prompt):

    url = (
        "https://generativelanguage.googleapis.com/"
        f"v1beta/models/{model}:generateContent"
        f"?key={API_KEY}"
    )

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
            "Content-Type": "application/json"
        },
        method="POST"
    )

    with urllib.request.urlopen(
        request,
        timeout=300
    ) as response:

        result = json.loads(response.read())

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

    # Membersihkan kemungkinan code fence
    if text.startswith("```"):
        text = text.replace("```json", "", 1)
        text = text.replace("```", "").strip()

    return json.loads(text)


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
    model,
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

    for attempt in range(3):

        try:

            result = ask_gemini(
                model,
                prompt
            )

            narration = result.get(
                "narration", ""
            ).strip()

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

            result["visual_queries"] = (
                result.get("visual_queries", [])[:6]
            )

            print(
                "Naskah berhasil:",
                result["actual_words"],
                "kata."
            )

            return result

        except Exception as error:

            last_error = error

            print(
                f"Percobaan {attempt + 1}/3 gagal:",
                str(error)
            )

            if attempt < 2:
                time.sleep(10 * (attempt + 1))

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

    model = get_gemini_model()

    chapter_plan = create_chapter_plan()

    script = {
        "title": TOPIC,
        "duration_minutes": DURATION,
        "language": "Indonesian",
        "model": model,
        "chapters": []
    }

    for chapter in chapter_plan:

        result = generate_chapter(
            model,
            chapter,
            len(chapter_plan)
        )

        script["chapters"].append(result)

        # Simpan setelah setiap bab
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
