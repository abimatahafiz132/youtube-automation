import os
import re
import json
import time
import random
import urllib.request
import urllib.error
from pathlib import Path

BASE_URL = "https://generativelanguage.googleapis.com/v1beta"
API_KEY = os.environ.get("GEMINI_API_KEY", "").strip()

if not API_KEY:
    raise RuntimeError(
        "GEMINI_API_KEY belum disetel di GitHub Secrets"
    )

SCENE_COUNT = int(os.environ.get("SCENE_COUNT", "6"))

TOPICS = [
    "sejarah peradaban kuno dan artefak nyata",
    "fenomena biologi dan perilaku hewan unik",
    "penemuan teknologi dan rekayasa mesin",
    "geologi, gunung api, dan misteri kedalaman laut",
    "sejarah maritim, penjelajahan, dan peta kuno",
    "ilmu kimia, cahaya, dan fisika sehari-hari",
    "arsitektur bersejarah dan keajaiban konstruksi",
    "sejarah kedokteran dan penemuan ilmiah penting",
    "fenomena cuaca ekstrem dan iklim bumi",
    "bahasa, sistem tulisan, dan asal-usul kata"
]

HISTORY_FILE = Path("cache/recent_titles.json")
HISTORY_FILE.parent.mkdir(parents=True, exist_ok=True)


def load_recent_titles():
    if HISTORY_FILE.exists():
        try:
            loaded = json.loads(HISTORY_FILE.read_text(encoding="utf-8"))
            if isinstance(loaded, list):
                return [str(t).strip() for t in loaded if str(t).strip()]
        except Exception:
            pass
    return []


def save_recent_title(title_text):
    titles = load_recent_titles()
    titles.append(title_text)
    titles = titles[-25:]
    HISTORY_FILE.write_text(
        json.dumps(titles, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )


recent_titles = load_recent_titles()
chosen_topic = random.choice(TOPICS)

avoid_clause = ""
if recent_titles:
    avoid_clause = (
        "\nJANGAN pilih topik atau judul yang sama atau mirip dengan judul berikut: "
        + "; ".join(recent_titles[-12:])
        + "."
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

    with urllib.request.urlopen(request, timeout=60) as response:
        result = json.loads(response.read().decode("utf-8"))

    models = []
    for item in result.get("models", []):
        methods = item.get("supportedGenerationMethods", [])
        name = item.get("name", "").replace("models/", "", 1)

        if "generateContent" in methods and "flash" in name.lower():
            models.append(name)

    return models


models = get_models()
if not models:
    raise RuntimeError(
        "Tidak ada model Flash yang mendukung generateContent."
    )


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
    if "latest" in n:
        return 60
    return 70


models.sort(key=model_priority)
print("Model tersedia:", models)
print("Topik terpilih:", chosen_topic)


# ==========================================
# PROMPT PEMBUAT NASKAH DAN ADEGAN VISUAL
# ==========================================

prompt = f"""
Buat satu naskah YouTube Shorts berbahasa Indonesia.

Kategori wajib kali ini:
{chosen_topic}
{avoid_clause}

SYARAT NASKAH:
1. Durasi target sekitar 40-50 detik (total sekitar 105-130 kata).
2. Kalimat pembuka harus langsung memancing rasa ingin tahu (hook kuat).
3. Informasi harus faktual dan akurat; jangan membuat klaim sejarah, sains, atau medis tanpa dasar.
4. Gunakan bahasa Indonesia yang jelas, mengalir, dan enak didengar saat dibacakan suara (hindari kalimat terlalu panjang dan berbelit).
5. Akhiri adegan terakhir dengan satu pertanyaan singkat yang relevan dan memancing komentar penonton.
6. Bagi naskah menjadi tepat {SCENE_COUNT} adegan berurutan yang saling menyambung.

SYARAT VISUAL PER ADEGAN:
- Setiap adegan memiliki `visual_query` dalam BAHASA INGGRIS.
- Kata kunci harus singkat (2-6 kata), spesifik menggambarkan isi adegan, dan cocok untuk pencarian foto/ilustrasi/gambar AI.
- Jangan gunakan kata seperti: viral, trending, aesthetic, best, amazing, beautiful.

OUTPUT HARUS JSON VALID DENGAN STRUKTUR INI:
{{
  "title": "Judul singkat dan menarik",
  "description": "Deskripsi singkat untuk YouTube Shorts",
  "hashtags": ["#fakta", "#edukasi", "#shorts"],
  "scenes": [
    {{
      "narration": "Narasi singkat untuk adegan 1",
      "visual_query": "specific english keyword scene 1"
    }}
  ]
}}

Jangan tambahkan teks atau markdown di luar JSON.
""".strip()


# ==========================================
# GENERATE CONTENT
# ==========================================

def generate(model):
    url = f"{BASE_URL}/models/{model}:generateContent"
    payload = {
        "contents": [
            {
                "parts": [{"text": prompt}]
            }
        ],
        "generationConfig": {
            "responseMimeType": "application/json",
            "temperature": 0.85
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

    with urllib.request.urlopen(request, timeout=120) as response:
        result = json.loads(response.read().decode("utf-8"))

    candidates = result.get("candidates", [])
    if not candidates:
        raise ValueError("Respons Gemini tidak memiliki candidates.")

    parts = candidates[0].get("content", {}).get("parts", [])
    if not parts or "text" not in parts[0]:
        raise ValueError("Respons Gemini tidak memiliki teks.")

    return parts[0]["text"]


def strip_code_fences(raw_text):
    text = raw_text.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*```$", "", text)
    return text.strip()


def validate_and_normalize(candidate):
    required = ["title", "description", "hashtags", "scenes"]
    for key in required:
        if key not in candidate:
            raise ValueError(f"JSON tidak memiliki field: {key}")

    title = str(candidate["title"]).strip()
    description = str(candidate["description"]).strip()
    hashtags = candidate["hashtags"]
    scenes = candidate["scenes"]

    if not title:
        raise ValueError("Judul kosong.")
    if not isinstance(hashtags, list) or not hashtags:
        raise ValueError("Field 'hashtags' harus berupa list tidak kosong.")
    if not isinstance(scenes, list) or len(scenes) != SCENE_COUNT:
        raise ValueError(
            f"Field 'scenes' harus berisi tepat {SCENE_COUNT} adegan."
        )

    cleaned_scenes = []
    narration_parts = []
    visual_queries = []

    for idx, sc in enumerate(scenes, start=1):
        if not isinstance(sc, dict):
            raise ValueError(f"Adegan ke-{idx} bukan object.")

        nar = re.sub(r"\s+", " ", str(sc.get("narration", "")).strip())
        vq = re.sub(r"\s+", " ", str(sc.get("visual_query", "")).strip())

        if not nar:
            raise ValueError(f"Narasi adegan ke-{idx} kosong.")
        if not vq:
            raise ValueError(f"Visual query adegan ke-{idx} kosong.")

        cleaned_scenes.append({
            "scene": idx,
            "narration": nar,
            "visual_query": vq
        })
        narration_parts.append(nar)
        visual_queries.append(vq)

    full_narration = " ".join(narration_parts).strip()
    word_count = len(full_narration.split())
    if word_count < 40:
        raise ValueError(f"Narasi terlalu pendek ({word_count} kata).")

    cleaned_tags = []
    for tag in hashtags:
        t = str(tag).strip()
        if t:
            if not t.startswith("#"):
                t = "#" + t.lstrip("#")
            cleaned_tags.append(t)

    return {
        "title": title,
        "topic": chosen_topic,
        "narration": full_narration,
        "description": description,
        "hashtags": cleaned_tags,
        "visual_queries": visual_queries,
        "scenes": cleaned_scenes
    }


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
            parsed = json.loads(strip_code_fences(raw))
            data = validate_and_normalize(parsed)
            selected_model = model
            break

        except urllib.error.HTTPError as e:
            error_text = e.read().decode("utf-8", errors="replace")
            print("HTTP:", e.code)
            print(error_text[:1000])
            last_error = error_text

            if e.code == 403:
                raise RuntimeError(
                    "Akses ditolak (HTTP 403). Periksa izin/kuota GEMINI_API_KEY."
                )

            if e.code not in (429, 500, 502, 503, 504):
                break

            time.sleep(3 * (attempt + 1))

        except Exception as e:
            print("Gagal:", str(e))
            last_error = str(e)
            time.sleep(1.5)

    if data:
        break


if not data:
    raise RuntimeError(
        "Semua model gagal membuat naskah. " + str(last_error)
    )


# ==========================================
# SIMPAN HASIL & RIWAYAT JUDUL
# ==========================================

os.makedirs("output", exist_ok=True)
output_file = os.path.join("output", "script.json")

with open(output_file, "w", encoding="utf-8") as f:
    json.dump(data, f, ensure_ascii=False, indent=2)

save_recent_title(data["title"])

print("\nNASKAH BERHASIL DIBUAT!")
print("Model:", selected_model)
print("Topik:", data["topic"])
print("Judul:", data["title"])
print("Jumlah kata narasi:", len(data["narration"].split()))
print("\nAdegan:")
for sc in data["scenes"]:
    print(f"  [{sc['scene']}] ({sc['visual_query']}) -> {sc['narration']}")
