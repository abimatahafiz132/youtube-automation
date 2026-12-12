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

CHAPTER_COUNT = int(os.environ.get("CHAPTER_COUNT", "12"))
WORDS_PER_CHAPTER = int(os.environ.get("WORDS_PER_CHAPTER", "360"))
TOTAL_TARGET_WORDS = CHAPTER_COUNT * WORDS_PER_CHAPTER
MIN_TOTAL_WORDS = int(TOTAL_TARGET_WORDS * 0.72)

HISTORY_FILE = Path("cache/recent_fiction_30m_titles.json")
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
    titles = titles[-40:]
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
    "drama keluarga, rahasia masa lalu, atau takdir"
]

POV_OPTIONS = [
    "sudut pandang orang pertama ('aku') yang intim dan reflektif",
    "sudut pandang orang ketiga terbatas yang dekat dengan batin tokoh utama",
    "narator pencerita yang mengalir seperti mendongengkan kisah panjang"
]

TONE_OPTIONS = [
    "penuh rasa ingin tahu dan ketegangan bertahap",
    "hangat, mendalam, dan menyentuh emosi",
    "misterius, atmosferik, dan penuh kejutan",
    "imajinatif, hidup, dan kaya detail"
]

recent_titles = load_recent_titles()
theme_inspiration = random.choice(FREE_THEME_SEEDS)
pov_choice = random.choice(POV_OPTIONS)
tone_choice = random.choice(TONE_OPTIONS)

avoid_clause = ""
if recent_titles:
    avoid_clause = (
        "\nJANGAN gunakan judul, premis, atau ide cerita yang sama atau mirip dengan cerita berikut: "
        + "; ".join(recent_titles[-20:])
        + "."
    )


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
    if "3.1" in n:
        return 10
    if "3" in n:
        return 20
    if "2.5" in n:
        return 30
    if "2.0" in n:
        return 40
    if "flash-lite" in n:
        return 50
    if "latest" in n:
        return 60
    return 70


models.sort(key=model_priority)
print("Model tersedia:", models)
print("Inspirasi tema bebas:", theme_inspiration)
print("Sudut pandang:", pov_choice)
print("Nuansa:", tone_choice)
print(f"Target panjang: {CHAPTER_COUNT} bab x ~{WORDS_PER_CHAPTER} kata = ~{TOTAL_TARGET_WORDS} kata")


def call_gemini(model: str, prompt_text: str, temperature: float = 0.9, json_mode: bool = False) -> str:
    url = f"{BASE_URL}/models/{model}:generateContent"
    gen_cfg = {"temperature": temperature}
    if json_mode:
        gen_cfg["responseMimeType"] = "application/json"

    payload = {
        "contents": [{"parts": [{"text": prompt_text}]}],
        "generationConfig": gen_cfg
    }

    last_err = None
    for attempt in range(3):
        try:
            req = urllib.request.Request(
                url,
                data=json.dumps(payload).encode("utf-8"),
                headers={
                    "Content-Type": "application/json",
                    "x-goog-api-key": API_KEY
                },
                method="POST"
            )
            with urllib.request.urlopen(req, timeout=240) as resp:
                result = json.loads(resp.read().decode("utf-8"))

            candidates = result.get("candidates", [])
            if not candidates:
                raise ValueError("Respons Gemini tidak memiliki candidates.")
            parts = candidates[0].get("content", {}).get("parts", [])
            if not parts or "text" not in parts[0]:
                raise ValueError("Respons Gemini tidak memiliki teks.")
            return parts[0]["text"]
        except urllib.error.HTTPError as e:
            err_body = e.read().decode("utf-8", errors="replace")
            last_err = f"HTTP {e.code}: {err_body[:400]}"
            if e.code == 403:
                raise RuntimeError("Akses ditolak (HTTP 403). Periksa GEMINI_API_KEY.")
            if e.code not in (429, 500, 502, 503, 504):
                raise RuntimeError(last_err)
            time.sleep(4 * (attempt + 1))
        except Exception as e:
            last_err = str(e)
            time.sleep(2 * (attempt + 1))

    raise RuntimeError(last_err or "Gagal menghubungi Gemini API.")


def run_with_model_fallback(prompt_text: str, temperature: float = 0.9, json_mode: bool = False) -> tuple[str, str]:
    last_err = None
    for m in models:
        try:
            out = call_gemini(m, prompt_text, temperature=temperature, json_mode=json_mode)
            return out, m
        except RuntimeError as e:
            if "403" in str(e):
                raise
            print(f"  [Model {m} gagal] {e}")
            last_err = e
    raise RuntimeError(f"Semua model gagal: {last_err}")


def strip_code_fences(raw_text: str) -> str:
    text = raw_text.strip()
    text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.IGNORECASE)
    text = re.sub(r"\s*```$", "", text)
    return text.strip()


def clean_prose(text: str) -> str:
    text = strip_code_fences(text)
    text = re.sub(r"^#+\s+.*$", "", text, flags=re.MULTILINE)
    text = re.sub(r"^\s*[-*•]\s+", "", text, flags=re.MULTILINE)
    paragraphs = [re.sub(r"\s+", " ", p).strip() for p in re.split(r"\n\s*\n+", text) if p.strip()]
    return "\n\n".join(paragraphs).strip()


# ==========================================
# LANGKAH 1: BUAT KERANGKA CERITA & DAFTAR BAB
# ==========================================

outline_prompt = f"""
Rancang satu cerita fiksi orisinal berbahasa Indonesia yang panjang (sekitar {TOTAL_TARGET_WORDS} kata) untuk video YouTube berdurasi minimal 30 menit.

Inspirasi tema bebas (boleh diubah, dicampur, atau dipilih tema fiksi apa pun):
{theme_inspiration}

Sudut pandang: {pov_choice}
Nuansa: {tone_choice}
{avoid_clause}

Bagi cerita menjadi tepat {CHAPTER_COUNT} bab berurutan dengan alur yang berkembang dari awal, konflik, pendalaman misteri/emosi, titik balik, klimaks, hingga penutup yang utuh.
Untuk tiap bab, tentukan `pacing` intonasi suara narator: salah satu dari "tenang", "penasaran", "tegang", "emosional", atau "penutup".

OUTPUT HARUS JSON VALID DENGAN STRUKTUR INI:
{{
  "title": "Judul cerita fiksi yang kuat",
  "premise": "Ringkasan premis & tokoh utama secara singkat",
  "description": "Deskripsi YouTube menarik tanpa membocorkan akhir cerita",
  "hashtags": ["#ceritafiksi", "#fiksi", "#ceritapanjang"],
  "thumbnail_prompt": "cinematic widescreen fiction illustration, dramatic lighting, no text, no watermark",
  "chapters": [
    {{
      "scene": 1,
      "chapter_title": "Judul Bab 1",
      "pacing": "tenang",
      "summary": "Ringkasan kejadian utama di bab ini dan bagaimana terhubung ke bab berikutnya",
      "visual_query": "english visual description 4-8 words without viral/trending/aesthetic/best/amazing/beautiful"
    }}
  ]
}}

Jangan tambahkan teks atau markdown di luar JSON.
""".strip()

print("\nMembuat kerangka cerita panjang...")
raw_outline, selected_model = run_with_model_fallback(outline_prompt, temperature=0.95, json_mode=True)
outline = json.loads(strip_code_fences(raw_outline))

title = re.sub(r"\s+", " ", str(outline.get("title", "Kisah Panjang")).strip())
premise = re.sub(r"\s+", " ", str(outline.get("premise", "")).strip())
description = str(outline.get("description", "")).strip()
thumbnail_prompt = re.sub(
    r"\s+",
    " ",
    str(outline.get("thumbnail_prompt") or f"{title}, atmospheric fiction scene, no text").strip()
)
raw_chapters = outline.get("chapters", [])
if not isinstance(raw_chapters, list) or len(raw_chapters) != CHAPTER_COUNT:
    raise ValueError(f"Kerangka harus memiliki tepat {CHAPTER_COUNT} bab.")

cleaned_tags = []
for tag in outline.get("hashtags", []):
    t = str(tag).strip()
    if t:
        if not t.startswith("#"):
            t = "#" + t.lstrip("#")
        cleaned_tags.append(t)

# ==========================================
# LANGKAH 2: TULIS NARASI TIAP BAB SECARA MENDALAM
# ==========================================

scenes = []
narration_parts = []
visual_queries = []
prior_context = premise

for idx, ch in enumerate(raw_chapters, start=1):
    ch_title = re.sub(r"\s+", " ", str(ch.get("chapter_title", f"Bab {idx}")).strip())
    ch_summary = re.sub(r"\s+", " ", str(ch.get("summary", "")).strip())
    pacing = str(ch.get("pacing", "penasaran")).strip().lower()
    if pacing not in ("tenang", "penasaran", "tegang", "emosional", "penutup"):
        pacing = "penasaran"
    vq = re.sub(r"\s+", " ", str(ch.get("visual_query") or f"{title} chapter {idx} fiction scene").strip())

    min_ch_words = max(200, int(WORDS_PER_CHAPTER * 0.75))
    chapter_prompt = f"""
Tulis narasi lengkap untuk Bab {idx} dari {CHAPTER_COUNT} berjudul "{ch_title}" dari cerita fiksi berjudul "{title}".

Sudut pandang: {pov_choice}
Nuansa keseluruhan: {tone_choice}
Irama/intonasi bab ini: {pacing}

Konteks sejauh ini:
{prior_context[-900:]}

Rencana kejadian Bab {idx}:
{ch_summary}

ATURAN PENULISAN UNTUK AUDIO & DURASI PANJANG:
1. Panjang narasi bab ini sekitar {WORDS_PER_CHAPTER} kata (minimal {min_ch_words} kata).
2. Tulis dalam bahasa Indonesia yang mengalir, jelas, hidup, dan kaya dialog/suasana/detail adegan agar enak didengarkan sebagai audiobook/cerita panjang.
3. Gunakan tanda baca (koma, titik, tanda seru, tanda tanya) secara wajar agar pengisi suara/TTS memiliki jeda napas dan penekanan kalimat yang alami.
4. Hindari kalimat yang terlalu berbelit tanpa titik/koma, dan jangan gunakan bullet/penomoran/judul bab di dalam isi narasi.
5. Akhiri bab dengan transisi yang halus menuju bagian berikutnya (kecuali bab terakhir yang harus menutup cerita dengan tuntas).

Tulis hanya isi narasi Bab {idx} saja.
""".strip()

    print(f"Menulis Bab {idx}/{CHAPTER_COUNT}: {ch_title} (target ~{WORDS_PER_CHAPTER} kata)...")
    raw_nar, _ = run_with_model_fallback(chapter_prompt, temperature=0.88, json_mode=False)
    nar = clean_prose(raw_nar)

    if len(nar.split()) < min_ch_words:
        expand_prompt = f"""
Lanjutkan dan perdalam narasi berikut tanpa mengulang kalimat yang sudah ada, dengan gaya dan sudut pandang yang sama, hingga mencapai minimal {min_ch_words} kata secara keseluruhan:

{nar}
""".strip()
        extra_raw, _ = run_with_model_fallback(expand_prompt, temperature=0.85, json_mode=False)
        extra_clean = clean_prose(extra_raw)
        if extra_clean:
            nar = (nar + "\n\n" + extra_clean).strip()

    scenes.append({
        "scene": idx,
        "chapter_title": ch_title,
        "pacing": pacing,
        "narration": nar,
        "visual_query": vq
    })
    narration_parts.append(nar)
    visual_queries.append(vq)

    tail_sentences = " ".join(re.split(r"(?<=[.!?])\s+", nar)[-3:]).strip()
    prior_context = f"{ch_title}: {tail_sentences}"

full_narration = "\n\n".join(narration_parts).strip()
total_words = len(full_narration.split())

if total_words < MIN_TOTAL_WORDS:
    raise RuntimeError(
        f"Total narasi terlalu pendek ({total_words} kata, minimal {MIN_TOTAL_WORDS} kata)."
    )

data = {
    "format": "longform_fiction_30m",
    "title": title,
    "theme_seed": theme_inspiration,
    "pov": pov_choice,
    "tone": tone_choice,
    "thumbnail_prompt": thumbnail_prompt,
    "narration": full_narration,
    "description": description,
    "hashtags": cleaned_tags,
    "visual_queries": visual_queries,
    "scenes": scenes
}

os.makedirs("output", exist_ok=True)
output_file = os.path.join("output", "script.json")
with open(output_file, "w", encoding="utf-8") as f:
    json.dump(data, f, ensure_ascii=False, indent=2)

save_recent_title(title)

est_minutes = total_words / 138.0
print("\nCERITA FIKSI PANJANG BERHASIL DIBUAT!")
print(f"Model utama : {selected_model}")
print(f"Judul       : {title}")
print(f"Jumlah bab  : {len(scenes)}")
print(f"Total kata  : {total_words} kata (estimasi durasi suara ~{est_minutes:.1f} menit)")
