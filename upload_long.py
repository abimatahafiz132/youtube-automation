import os
import re
import json
import time
import urllib.error
import urllib.request
import urllib.parse
from pathlib import Path

# ==================================================
# 1. KONFIGURASI UPLOAD YOUTUBE (VIDEO PANJANG)
# ==================================================

OUTPUT = Path("output")
SCRIPT_PATH = OUTPUT / "script.json"

VIDEO_CANDIDATES = [
    Path(os.getenv("LONG_VIDEO_PATH", "output/long_video.mp4")),
    OUTPUT / "long_video.mp4",
    OUTPUT / "video.mp4"
]
THUMB_PATH = Path(os.getenv("THUMBNAIL_PATH", "output/thumbnail.jpg"))

CLIENT_ID = os.getenv("YOUTUBE_CLIENT_ID", "").strip()
CLIENT_SECRET = os.getenv("YOUTUBE_CLIENT_SECRET", "").strip()
REFRESH_TOKEN = os.getenv("YOUTUBE_REFRESH_TOKEN", "").strip()

# Default 'private' agar aman saat uji coba; ubah ke 'public' jika siap tayang publik
PRIVACY_STATUS = os.getenv("YOUTUBE_PRIVACY", "private").lower().strip()
if PRIVACY_STATUS not in ("private", "unlisted", "public"):
    PRIVACY_STATUS = "private"

# Kategori YouTube: '24' = Entertainment, '1' = Film & Animation, '27' = Education
CATEGORY_ID = os.getenv("YOUTUBE_CATEGORY_ID", "24").strip()
MADE_FOR_KIDS = os.getenv("YOUTUBE_MADE_FOR_KIDS", "false").lower().strip() in ("1", "true", "yes")
DRY_RUN = os.getenv("DRY_RUN", "false").lower().strip() in ("1", "true", "yes")


# ==================================================
# 2. BACA METADATA CERITA & FILE VIDEO
# ==================================================

if not SCRIPT_PATH.exists():
    raise FileNotFoundError("File output/script.json tidak ditemukan.")

script_data = json.loads(SCRIPT_PATH.read_text(encoding="utf-8"))

raw_title = re.sub(r"\s+", " ", str(script_data.get("title", "Cerita Fiksi")).strip())
# Batas judul YouTube maksimal 100 karakter
yt_title = raw_title[:100].strip()

base_desc = str(script_data.get("description", "")).strip()
raw_tags = script_data.get("hashtags", [])

cleaned_tags = []
hashtag_strings = []
if isinstance(raw_tags, list):
    for t in raw_tags:
        s = str(t).strip()
        if not s:
            continue
        clean_word = re.sub(r"[^\w\s-]", "", s.lstrip("#")).strip()
        if clean_word and clean_word not in cleaned_tags:
            cleaned_tags.append(clean_word)
        tag_hash = "#" + clean_word.replace(" ", "")
        if clean_word and tag_hash not in hashtag_strings:
            hashtag_strings.append(tag_hash)

# Tambahkan timestamp bab bila tersedia di audio_meta.json
chapters_block = ""
meta_path = OUTPUT / "audio_meta.json"
if meta_path.exists():
    try:
        meta = json.loads(meta_path.read_text(encoding="utf-8"))
        m_scenes = meta.get("scenes", [])
        if isinstance(m_scenes, list) and len(m_scenes) >= 2:
            lines = ["\n\nBagian Cerita:"]
            for idx, sc in enumerate(m_scenes):
                sec = int(float(sc.get("start", 0.0) or 0.0))
                mm = sec // 60
                ss = sec % 60
                chap = re.sub(r"\s+", " ", str(sc.get("chapter_title", f"Bagian {idx + 1}")).strip())
                lines.append(f"{mm:02d}:{ss:02d} - {chap}")
            chapters_block = "\n".join(lines)
    except Exception:
        pass

desc_parts = []
if base_desc:
    desc_parts.append(base_desc)
if chapters_block:
    desc_parts.append(chapters_block)
if hashtag_strings:
    desc_parts.append("\n\n" + " ".join(hashtag_strings[:8]))

yt_description = "\n".join(desc_parts).strip()[:4900]

video_path = None
for cand in VIDEO_CANDIDATES:
    if cand.exists() and cand.is_file() and cand.stat().st_size > 10000:
        video_path = cand
        break

if not video_path:
    raise FileNotFoundError(
        "File video panjang tidak ditemukan (cek output/long_video.mp4 atau output/video.mp4)."
    )

print(f"Judul Upload : {yt_title}")
print(f"File Video   : {video_path} ({video_path.stat().st_size / (1024 * 1024):.2f} MB)")
print(f"Status       : {PRIVACY_STATUS}")
print(f"Thumbnail    : {THUMB_PATH if THUMB_PATH.exists() else 'Tidak ada'}")

if DRY_RUN:
    print("DRY_RUN aktif: melewati proses autentikasi dan upload ke YouTube.")
    raise SystemExit(0)


# ==================================================
# 3. OAUTH REFRESH TOKEN & UPLOAD YOUTUBE API
# ==================================================

if not (CLIENT_ID and CLIENT_SECRET and REFRESH_TOKEN):
    raise RuntimeError(
        "Kredensial YouTube belum lengkap. Pastikan YOUTUBE_CLIENT_ID, "
        "YOUTUBE_CLIENT_SECRET, dan YOUTUBE_REFRESH_TOKEN tersedia."
    )


def get_access_token() -> str:
    token_url = "https://oauth2.googleapis.com/token"
    form_data = urllib.parse.urlencode({
        "client_id": CLIENT_ID,
        "client_secret": CLIENT_SECRET,
        "refresh_token": REFRESH_TOKEN,
        "grant_type": "refresh_token"
    }).encode("utf-8")

    req = urllib.request.Request(
        token_url,
        data=form_data,
        headers={"Content-Type": "application/x-www-form-urlencoded"},
        method="POST"
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))

    token = data.get("access_token", "")
    if not token:
        raise RuntimeError("Gagal mendapatkan access_token dari Google OAuth.")
    return token


def upload_video_resumable(access_token: str, file_path: Path) -> dict:
    metadata = {
        "snippet": {
            "title": yt_title,
            "description": yt_description,
            "tags": cleaned_tags[:25],
            "categoryId": CATEGORY_ID
        },
        "status": {
            "privacyStatus": PRIVACY_STATUS,
            "selfDeclaredMadeForKids": MADE_FOR_KIDS
        }
    }

    init_url = (
        "https://www.googleapis.com/upload/youtube/v3/videos"
        "?uploadType=resumable&part=snippet,status"
    )
    body_bytes = json.dumps(metadata).encode("utf-8")

    init_req = urllib.request.Request(
        init_url,
        data=body_bytes,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json; charset=UTF-8",
            "X-Upload-Content-Length": str(file_path.stat().st_size),
            "X-Upload-Content-Type": "video/mp4"
        },
        method="POST"
    )

    with urllib.request.urlopen(init_req, timeout=60) as init_resp:
        upload_url = init_resp.headers.get("Location")

    if not upload_url:
        raise RuntimeError("YouTube API tidak mengembalikan upload session URI.")

    video_bytes = file_path.read_bytes()

    for attempt in range(3):
        try:
            put_req = urllib.request.Request(
                upload_url,
                data=video_bytes,
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Content-Type": "video/mp4",
                    "Content-Length": str(len(video_bytes))
                },
                method="PUT"
            )
            with urllib.request.urlopen(put_req, timeout=300) as put_resp:
                return json.loads(put_resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            err_msg = e.read().decode("utf-8", errors="replace")[:500]
            if e.code in (429, 500, 502, 503, 504) and attempt < 2:
                time.sleep(5 * (attempt + 1))
                continue
            raise RuntimeError(f"Upload video gagal (HTTP {e.code}): {err_msg}")


def set_thumbnail(access_token: str, video_id: str, thumb_file: Path):
    if not thumb_file.exists() or not thumb_file.is_file():
        return
    url = f"https://www.googleapis.com/upload/youtube/v3/thumbnails/set?videoId={urllib.parse.quote(video_id)}"
    thumb_bytes = thumb_file.read_bytes()
    req = urllib.request.Request(
        url,
        data=thumb_bytes,
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "image/jpeg",
            "Content-Length": str(len(thumb_bytes))
        },
        method="POST"
    )
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            resp.read()
        print("Thumbnail berhasil dipasang ke video.")
    except urllib.error.HTTPError as e:
        err_msg = e.read().decode("utf-8", errors="replace")[:300]
        print(f"Peringatan: gagal memasang thumbnail (HTTP {e.code}): {err_msg}")


token = get_access_token()
print("Mengunggah video ke YouTube...")
uploaded = upload_video_resumable(token, video_path)
video_id = uploaded.get("id", "")

if not video_id:
    raise RuntimeError("Upload selesai tetapi video ID tidak ditemukan.")

set_thumbnail(token, video_id, THUMB_PATH)

result_info = {
    "video_id": video_id,
    "url": f"https://www.youtube.com/watch?v={video_id}",
    "title": yt_title,
    "privacy_status": PRIVACY_STATUS
}
(OUTPUT / "upload_result.json").write_text(
    json.dumps(result_info, ensure_ascii=False, indent=2),
    encoding="utf-8"
)

print("\nUPLOAD YOUTUBE BERHASIL!")
print(f"Video ID : {video_id}")
print(f"URL      : {result_info['url']}")
print(f"Status   : {PRIVACY_STATUS}")
