
import os
import json
import time
import urllib.request
import urllib.error

BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
API_KEY = os.environ.get("GEMINI_API_KEY")

if not API_KEY:
    raise RuntimeError(
        "GEMINI_API_KEY belum disetel di GitHub Secrets"
    )

# ==========================================
# CARI MODEL YANG TERSEDIA
# ==========================================

def get_models():

    url = BASE_URL + "/models?pageSize=1000"

    request = urllib.request.Request(
        url,
        headers={"x-goog-api-key": API_KEY}
    )

    with urllib.request.urlopen(
        request, timeout=60
    ) as response:
        result = json.loads(response.read())

    models = []

    for item in result.get("models", []):

        methods = item.get(
            "supportedGenerationMethods", []
        )

        name = item.get("name", "").replace(
            "models/", "", 1
        )

        if (
            "generateContent" in methods
            and "flash" in name.lower()
        ):
            models.append(name)

    return models


models = get_models()

if not models:
    raise RuntimeError(
        "Tidak ada model Flash yang mendukung generateContent."
    )

# Prioritaskan model Flash yang tersedia.
def model_priority(name):

    name = name.lower()

    if "latest" in name:
        return 0

    if "3" in name:
        return 1

    if "2.5" in name:
        return 2

    if "2.0" in name:
        return 3

    return 4


models.sort(key=model_priority)

print("Model tersedia:", models)

# ==========================================
# PROMPT PEMBUAT NASKAH DAN VISUAL
# ==========================================

prompt = """
Buat satu naskah YouTube Shorts berbahasa Indonesia.

Tema:
Fakta menarik sains, teknologi, sejarah,
alam semesta, alam, dan pengetahuan umum.

SYARAT NASKAH:

1. Durasi sekitar 40-50 detik.
2. Pembukaan harus sangat menarik.
3. Informasi harus faktual.
4. Gunakan bahasa Indonesia sederhana.
5. Buat narasi yang enak didengar.
6. Akhiri dengan pertanyaan untuk penonton.
7. Jangan membuat klaim sejarah tanpa dasar.

SYARAT VISUAL:

Buat 6 kata kunci pencarian gambar dalam BAHASA INGGRIS.

Kata kunci harus:
- Spesifik sesuai isi setiap bagian narasi.
- Menggambarkan objek atau kejadian yang benar.
- Cocok untuk pencarian foto dan ilustrasi.
- Tidak berupa kalimat panjang.
- Tidak mengandung kata-kata seperti viral,
  trending, atau beautiful.

Contoh untuk tema Cleopatra:

[
  "Cleopatra ancient Egyptian portrait",
  "Great Pyramid of Giza aerial photograph",
  "Ancient Egypt historical illustration",
  "Cleopatra ancient Egyptian statue",
  "Ancient Egyptian civilization artifacts",
  "Ancient Egypt temple architecture"
]

OUTPUT HARUS JSON VALID:

{
  "title": "Judul video",
  "narration": "Naskah narasi lengkap",
  "description": "Deskripsi YouTube",
  "hashtags": [
    "#sejarah",
    "#fakta",
    "#shorts"
  ],
  "visual_queries": [
    "English image search keyword 1",
    "English image search keyword 2",
    "English image search keyword 3",
    "English image search keyword 4",
    "English image search keyword 5",
    "English image search keyword 6"
  ]
}

Jangan tambahkan Markdown atau penjelasan di luar JSON.
"""

# ==========================================
# GENERATE CONTENT
# ==========================================

def generate(model):

    url = (
        BASE_URL
        + "/models/"
        + model
        + ":generateContent"
    )

    payload = {
        "contents": [
            {
                "parts": [
                    {"text": prompt}
                ]
            }
        ],
        "generationConfig": {
            "responseMimeType": "application/json",
            "temperature": 0.8
        }
    }

    request = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": API_KEY
        },
        method="POST"
    )

    with urllib.request.urlopen(
        request, timeout=120
    ) as response:
        result = json.loads(response.read())

    return result["candidates"][0]["content"]["parts"][0]["text"]


# ==========================================
# COBA MODEL SECARA BERGANTIAN
# ==========================================

data = None
selected_model = None
last_error = None

for model in models:

    print("\nMencoba model:", model)

    for attempt in range(2):

        try:

            raw = generate(model)
            candidate = json.loads(raw)

            required = [
                "title",
                "narration",
                "description",
                "hashtags",
                "visual_queries"
            ]

            for key in required:
                if key not in candidate:
                    raise ValueError(
                        "JSON tidak memiliki field: " + key
                    )

            if len(candidate["visual_queries"]) < 3:
                raise ValueError(
                    "Kata kunci visual kurang dari 3."
                )

            if not candidate["narration"].strip():
                raise ValueError("Narasi kosong.")

            data = candidate
            selected_model = model
            break

        except urllib.error.HTTPError as e:

            error_text = e.read().decode(
                "utf-8", errors="replace"
            )

            print("HTTP:", e.code)
            print(error_text[:1000])

            last_error = error_text

            if e.code not in (429, 500, 502, 503, 504):
                break

            time.sleep(3)

        except Exception as e:

            print("Gagal:", str(e))
            last_error = str(e)
            break

    if data:
        break


if not data:
    raise RuntimeError(
        "Semua model gagal membuat naskah. "
        + str(last_error)
    )

# ==========================================
# SIMPAN HASIL
# ==========================================

os.makedirs("output", exist_ok=True)

with open(
    "output/script.json",
    "w",
    encoding="utf-8"
) as f:

    json.dump(
        data,
        f,
        ensure_ascii=False,
        indent=2
    )

print("\nNASKAH BERHASIL DIBUAT!")
print("Model:", selected_model)
print("Judul:", data["title"])

print("\nKata kunci visual:")

for query in data["visual_queries"]:
    print("-", query)
