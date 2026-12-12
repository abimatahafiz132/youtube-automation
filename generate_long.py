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

SCENE_COUNT = int(os.environ.get("SCENE_COUNT", "12"))
TARGET_WORDS = int(os.environ.get("TARGET_WORDS", "700"))
MIN_WORDS = max(150, int(TARGET_WORDS * 0.7))

HISTORY_FILE = Path("cache/recent_fiction_long_titles.json")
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
    titles = titles[-35:]
    HISTORY_FILE.write_text(
        json.dumps(titles, ensure_ascii=False, indent=2),
        encoding="utf-8"
    )


FREE_THEME_SEEDS = [
    "dunia paralel atau anomali ruang dan waktu",
    "kehidupan sehari-hari dengan rahasia tersembunyi",
    "mitologi, sihir, atau dunia fantasi orisinal",
    "misteri, detektif, atau teka-teki yang tak terduga",
    "perjalanan emosional, persahabatan, atau pengorbanan",
    "masa depan jauh, robotika, atau eksplorasi galaksi",
    "latar sejarah rekaan atau kota tua penuh teka-teki",
    "horor psikologis halus atau supranatural atmosferik",
    "petualangan di alam liar, lautan, atau pegunungan",
    "komedi situasi unik atau ironi kehidupan"
]

POV_OPTIONS = [
    "sudut pandang orang pertama ('aku') yang intim",
    "sudut pandang orang ketiga terbatas yang fokus pada satu tokoh utama",
    "narator pencerita yang mengalir seperti mendongengkan kisah pada pendengar"
]

TONE_OPTIONS = [
    "penuh rasa ingin tahu dan ketegangan bertahap",
    "hangat, reflektif, dan menyentuh emosi",
    "gelap, misterius, dan penuh kejutan",
    "hidup, imajinatif, dan dinamis"
]

recent_titles = load_recent_titles()
theme_inspiration = random.choice(FREE_THEME_SEEDS)
pov_choice = random.choice(POV_OPTIONS)
tone_choice = random.choice(TONE_OPTIONS)

avoid_clause = ""
if recent_titles:
    avoid_clause = (
        "\nJANGAN gunakan judul, premis, atau ide cerita yang sama atau mirip dengan cerita berikut: "
        + "; ".join(recent_titles[-18:])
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
print("Inspirasi tema bebas:", theme_inspiration)
print("Sudut pandang:", pov_choice)
print("Nuansa:", tone_choice)


# ==========================================
# PROMPT CERITA FIKSI BERTEMA BEBAS
# ==========================================

prompt = f"""
Buat satu naskah cerita fiksi orisinal berbahasa Indonesia untuk video YouTube berdurasi panjang.

Kebebasan tema:
Tema cerita BEBAS sepenuhnya. Gunakan "{theme_inspiration}" hanya sebagai pemancing ide awal—Anda bebas mengubah, mencampur, atau memilih tema fiksi apa pun yang paling menarik dan orisinal.
Gunakan {pov_choice} dengan nuansa {tone_choice}.
{avoid_clause}

ATURAN CERITA FIKSI:
1. Sepenuhnya fiktif dan orisinal (bukan fakta sejarah/sains/berita nyata).
2. Memiliki alur cerita utuh: pembukaan yang menarik, perkembangan konflik/misteri, titik balik/klimaks, dan penutup yang berkesan.
3. Panjang total narasi sekitar {TARGET_WORDS} kata (minimal {MIN_WORDS} kata) agar pas untuk video berdurasi panjang.
4. Gunakan bahasa Indonesia yang alami, hidup, mudah didengar saat dibacakan narator, dan tanpa format bullet/penomoran di dalam narasi.
5. Bagi cerita menjadi tepat {SCENE_COUNT} bagian/adegan berurutan.
6. Setiap adegan memiliki:
   - `chapter_title`: judul singkat bagian (2-5 kata)
   - `narration`: narasi adegan (sekitar {max(30, TARGET_WORDS // SCENE_COUNT)} kata)
   - `visual_query`: deskripsi visual singkat dalam BAHASA INGGRIS (4-8 kata, menggambarkan adegan/latar/suasana fiksi tersebut, tanpa kata viral/trending/aesthetic/best/amazing/beautiful)
7. Sertakan juga `thumbnail_prompt` singkat dalam BAHASA INGGRIS untuk ilustrasi sampul video (tanpa teks di dalam gambar).

OUTPUT HARUS JSON VALID DENGAN STRUKTUR INI:
{{
  "title": "Judul cerita fiksi yang memikat",
  "description": "Deskripsi video YouTube yang menarik tanpa membocorkan akhir cerita",
  "hashtags": ["#ceritafiksi", "#fiksi", "#storytime"],
  "thumbnail_prompt": "cinematic fiction illustration of main story scene, atmospheric lighting, no text",
  "scenes": [
    {{
      "scene": 1,
      "chapter_title": "Judul Bagian 1",
      "narration": "Isi narasi bagian 1...",
      "visual_query": "english visual description scene 1"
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
            "temperature": 0.95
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

    with urllib.request.urlopen(request, timeout=180) as response:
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
    thumbnail_prompt = re.sub(
        r"\s+",
        " ",
        str(candidate.get("thumbnail_prompt", f"{title} fiction story illustration, dramatic lighting, no text")).strip()
    )

    if not title:
        raise ValueError("Judul cerita kosong.")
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

        chapter_title = re.sub(
            r"\s+", " ", str(sc.get("chapter_title", f"Bagian {idx}")).strip()
        )
        nar = re.sub(r"\s+", " ", str(sc.get("narration", "")).strip())
        vq = re.sub(r"\s+", " ", str(sc.get("visual_query", "")).strip())

        if not nar:
            raise ValueError(f"Narasi adegan ke-{idx} kosong.")
        if not vq:
            raise ValueError(f"Visual query adegan ke-{idx} kosong.")

        cleaned_scenes.append({
            "scene": idx,
            "chapter_title": chapter_title,
            "narration": nar,
            "visual_query": vq
        })
        narration_parts.append(nar)
        visual_queries.append(vq)

    full_narration = "\n\n".join(narration_parts).strip()
    word_count = len(full_narration.split())
    if word_count < MIN_WORDS:
        raise ValueError(
            f"Cerita terlalu pendek ({word_count} kata, minimal {MIN_WORDS} kata)."
        )

    cleaned_tags = []
    for tag in hashtags:
        t = str(tag).strip()
        if t:
            if not t.startswith("#"):
                t = "#" + t.lstrip("#")
            cleaned_tags.append(t)

    return {
        "format": "longform_free_fiction",
        "title": title,
        "theme_seed": theme_inspiration,
        "pov": pov_choice,
        "tone": tone_choice,
        "thumbnail_prompt": thumbnail_prompt,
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
        "Semua model gagal membuat cerita fiksi. " + str(last_error)
    )


# ==========================================
# SIMPAN HASIL & RIWAYAT JUDUL
# ==========================================

os.makedirs("output", exist_ok=True)
output_file = os.path.join("output", "script.json")

with open(output_file, "w", encoding="utf-8") as f:
    json.dump(data, f, ensure_ascii=False, indent=2)

save_recent_title(data["title"])

print("\nCERITA FIKSI BERTEMA BEBAS BERHASIL DIBUAT!")
print("Model:", selected_model)
print("Judul:", data["title"])
print("Jumlah kata:", len(data["narration"].split()))
print("Jumlah adegan:", len(data["scenes"]))
