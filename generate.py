
import os
import json
import time
import socket
import urllib.request
import urllib.error

API_KEY = os.environ.get("GEMINI_API_KEY")

if not API_KEY:
    raise RuntimeError(
        "GEMINI_API_KEY belum disetel di GitHub Secrets"
    )

BASE_URL = "https://generativelanguage.googleapis.com/v1beta"

# Status HTTP yang bisa dicoba kembali
RETRYABLE_CODES = {429, 500, 502, 503, 504}

# ==================================================
# FUNGSI REQUEST DENGAN AUTO RETRY
# ==================================================

def request_json(url, data=None, timeout=180, retries=4):

    headers = {
        "Content-Type": "application/json",
        "x-goog-api-key": API_KEY
    }

    request = urllib.request.Request(
        url,
        data=data,
        headers=headers,
        method="POST" if data is not None else "GET"
    )

    for attempt in range(retries + 1):

        try:
            with urllib.request.urlopen(
                request, timeout=timeout
            ) as response:
                return json.loads(response.read())

        except urllib.error.HTTPError as e:

            body = e.read().decode(
                "utf-8", errors="replace"
            )

            if e.code not in RETRYABLE_CODES:
                print("HTTP Error:", e.code)
                print(body)
                raise

            if attempt == retries:
                print("Retry habis. HTTP:", e.code)
                print(body)
                raise

            retry_after = e.headers.get("Retry-After")

            try:
                delay = float(retry_after)
            except (TypeError, ValueError):
                delay = min(5 * (2 ** attempt), 60)

            delay = min(max(delay, 1), 120)

            print(
                f"HTTP {e.code}. "
                f"Mencoba ulang dalam {delay} detik..."
            )
            time.sleep(delay)

        except (
            urllib.error.URLError,
            TimeoutError,
            socket.timeout
        ) as e:

            if attempt == retries:
                print("Koneksi gagal:", str(e))
                raise

            delay = min(5 * (2 ** attempt), 60)

            print(
                f"Koneksi bermasalah. "
                f"Retry dalam {delay} detik..."
            )
            time.sleep(delay)

    raise RuntimeError("Request gagal setelah semua percobaan.")


# ==================================================
# 1. AMBIL DAFTAR MODEL
# ==================================================

print("Mengambil daftar model Gemini...")

list_url = BASE_URL + "/models?pageSize=1000"

model_data = request_json(
    list_url,
    timeout=60,
    retries=3
)

available = []

for model in model_data.get("models", []):

    methods = model.get("supportedGenerationMethods", [])

    if "generateContent" in methods:

        name = model.get("name", "")

        if name.startswith("models/"):
            name = name.replace("models/", "", 1)

        available.append(name)

print("\nModel yang tersedia:")

for name in available:
    print("-", name)


# ==================================================
# 2. PILIH MODEL UTAMA DAN CADANGAN
# ==================================================

preferences = [
    "gemini-3.8-flash",
    "gemini-3.5-flash-lite",
    "gemini-3.7-flash",
    "gemini-3.6-flash",
    "gemini-3.5-flash"
]

# Model pilihan didahulukan.
# Jika gagal, coba maksimal 3 model cadangan lain.

candidates = [
    m for m in preferences if m in available
]

for m in available:
    if m not in candidates and len(candidates) < 8:
        candidates.append(m)

if not candidates:
    raise RuntimeError(
        "Tidak ditemukan model yang mendukung generateContent."
    )

print("\nUrutan model yang akan dicoba:")

for name in candidates:
    print("-", name)


# ==================================================
# 3. PROMPT NASKAH YOUTUBE SHORTS
# ==================================================

prompt = """
Buat satu naskah YouTube Shorts berbahasa Indonesia.

Tema: fakta menarik sains, teknologi, sejarah,
alam semesta, dan pengetahuan umum.

Syarat:
- Durasi narasi sekitar 45 detik.
- Pembukaan menarik perhatian.
- Informasi faktual, jangan mengarang.
- Bahasa sederhana dan mudah dipahami.
- Akhiri dengan pertanyaan untuk penonton.

Hasilkan JSON dengan format:
{
  "title": "Judul video",
  "narration": "Naskah narasi lengkap",
  "description": "Deskripsi video",
  "hashtags": ["#sains", "#fakta"]
}
"""

payload = {
    "contents": [{
        "parts": [{"text": prompt}]
    }],
    "generationConfig": {
        "responseMimeType": "application/json"
    }
}


# ==================================================
# 4. GENERATE DENGAN AUTO FALLBACK
# ==================================================

result = None
selected_model = None

for MODEL in candidates:

    print("\nMencoba model:", MODEL)

    url = (
        BASE_URL
        + "/models/"
        + MODEL
        + ":generateContent"
    )

    try:

        result = request_json(
            url,
            data=json.dumps(payload).encode("utf-8"),
            timeout=180,
            retries=4
        )

        selected_model = MODEL

        print("Berhasil menggunakan model:", MODEL)
        break

    except urllib.error.HTTPError as e:

        print(
            f"Model {MODEL} gagal dengan HTTP {e.code}."
        )

        if e.code not in RETRYABLE_CODES and e.code != 404:
            raise

        print("Mencoba model cadangan...")

    except (
        urllib.error.URLError,
        TimeoutError,
        socket.timeout
    ) as e:

        print("Model gagal karena koneksi:", str(e))
        print("Mencoba model cadangan...")


if result is None:
    raise RuntimeError(
        "Semua model gagal. "
        "Silakan coba kembali nanti."
    )


# ==================================================
# 5. AMBIL DAN VALIDASI JSON
# ==================================================

try:

    candidates_result = result.get("candidates", [])

    if not candidates_result:
        raise RuntimeError(
            "AI tidak mengembalikan kandidat naskah."
        )

    parts = candidates_result[0]["content"]["parts"]

    text = "".join(
        part.get("text", "") for part in parts
    )

    data = json.loads(text)

    required = [
        "title",
        "narration",
        "description",
        "hashtags"
    ]

    for key in required:
        if key not in data:
            raise ValueError(
                f"Data JSON tidak memiliki: {key}"
            )

except (KeyError, IndexError, ValueError, TypeError) as e:

    raise RuntimeError(
        f"Gagal membaca hasil JSON dari AI: {e}"
    )


# ==================================================
# 6. SIMPAN HASIL
# ==================================================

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

print("\n================================")
print("NASKAH BERHASIL DIBUAT!")
print("================================")
print("Model:", selected_model)
print("Judul:", data["title"])
print("File: output/script.json")
