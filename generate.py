
import os
import json
import urllib.request

API_KEY = os.environ["GEMINI_API_KEY"]

MODEL = os.environ.get(
    "GEMINI_MODEL",
    "gemini-2.5-flash"
)

PROMPT = """
Buat satu naskah YouTube Shorts berbahasa Indonesia.

Tema: fakta menarik sains, teknologi, sejarah,
alam semesta, dan pengetahuan umum.

Syarat:
- Durasi narasi sekitar 45 detik.
- Pembukaan harus menarik perhatian.
- Informasi harus faktual dan tidak mengarang.
- Gunakan bahasa sederhana.
- Akhiri dengan ajakan berdiskusi.

Keluarkan JSON dengan format:
{
  "title": "Judul video",
  "narration": "Naskah narasi lengkap",
  "description": "Deskripsi video",
  "hashtags": ["#sains", "#fakta"]
}
"""

url = (
    "https://generativelanguage.googleapis.com/"
    f"v1beta/models/{MODEL}:generateContent"
)

payload = {
    "contents": [{
        "parts": [{"text": PROMPT}]
    }],
    "generationConfig": {
        "responseMimeType": "application/json"
    }
}

req = urllib.request.Request(
    url,
    data=json.dumps(payload).encode("utf-8"),
    headers={
        "Content-Type": "application/json",
        "x-goog-api-key": API_KEY
    },
    method="POST"
)

with urllib.request.urlopen(req, timeout=120) as response:
    result = json.loads(response.read())

text = result["candidates"][0]["content"]["parts"][0]["text"]
data = json.loads(text)

os.makedirs("output", exist_ok=True)

with open("output/script.json", "w", encoding="utf-8") as f:
    json.dump(data, f, ensure_ascii=False, indent=2)

print("Naskah berhasil dibuat:")
print(data["title"])
