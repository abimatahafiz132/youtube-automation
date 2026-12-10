
import os
import json
import urllib.request
import urllib.error

API_KEY = os.environ.get("GEMINI_API_KEY")

if not API_KEY:
    raise RuntimeError("GEMINI_API_KEY belum disetel di GitHub Secrets")

BASE_URL = "https://generativelanguage.googleapis.com/v1beta"

# 1. Minta Google menampilkan model yang tersedia
list_url = BASE_URL + "/models?pageSize=1000"

list_request = urllib.request.Request(
    list_url,
    headers={"x-goog-api-key": API_KEY}
)

try:
    with urllib.request.urlopen(list_request, timeout=60) as response:
        model_data = json.loads(response.read())

except urllib.error.HTTPError as e:
    print("Gagal mengambil daftar model.")
    print("HTTP:", e.code)
    print(e.read().decode("utf-8", errors="replace"))
    raise

# 2. Cari model yang mendukung generateContent
available = []

for model in model_data.get("models", []):
    methods = model.get("supportedGenerationMethods", [])

    if "generateContent" in methods:
        name = model.get("name", "")
        if name.startswith("models/"):
            name = name.replace("models/", "", 1)

        available.append(name)

print("Model yang mendukung generateContent:")
for name in available:
    print("-", name)

# Pilih model modern yang tersedia pada akun
preferences = [
    "gemini-3.8-flash",
    "gemini-3.5-flash-lite",
    "gemini-3.7-flash",
    "gemini-3.6-flash",
    "gemini-3.5-flash"
]

MODEL = next(
    (m for m in preferences if m in available),
    None
)

if not MODEL:
    raise RuntimeError(
        "Tidak ditemukan model pilihan. "
        "Periksa daftar model pada log Actions."
    )

print("Model yang dipilih:", MODEL)

# 3. Buat naskah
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

url = (
    BASE_URL
    + "/models/"
    + MODEL
    + ":generateContent"
)

payload = {
    "contents": [{
        "parts": [{"text": prompt}]
    }],
    "generationConfig": {
        "responseMimeType": "application/json"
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

try:
    with urllib.request.urlopen(request, timeout=120) as response:
        result = json.loads(response.read())

except urllib.error.HTTPError as e:
    print("Gagal membuat naskah.")
    print("Model:", MODEL)
    print("HTTP:", e.code)
    print(e.read().decode("utf-8", errors="replace"))
    raise

# 4. Simpan hasil
text = result["candidates"][0]["content"]["parts"][0]["text"]
data = json.loads(text)

os.makedirs("output", exist_ok=True)

with open("output/script.json", "w", encoding="utf-8") as f:
    json.dump(data, f, ensure_ascii=False, indent=2)

print("Naskah berhasil dibuat!")
print("Judul:", data["title"])
