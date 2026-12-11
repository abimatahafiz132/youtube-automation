import os
import sys
import json
import time
import random

from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload
from googleapiclient.errors import HttpError


# ==========================================
# KONFIGURASI
# ==========================================

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload"
]

VIDEO_PATH = "output/video.mp4"
SCRIPT_PATH = "output/script.json"
RESULT_PATH = "output/upload_result.json"

# private | unlisted | public
# Ubah lewat environment YOUTUBE_PRIVACY di workflow.
PRIVACY = os.environ.get(
    "YOUTUBE_PRIVACY", "private"
).strip().lower()

if PRIVACY not in ("private", "unlisted", "public"):
    PRIVACY = "private"

# Tandai video sebagai konten buatan/diubah AI.
# Set YOUTUBE_AI_DISCLOSURE=false untuk mematikan.
AI_DISCLOSURE = os.environ.get(
    "YOUTUBE_AI_DISCLOSURE", "true"
).strip().lower() != "false"

CATEGORY_ID = "27"  # Education

DEFAULT_TAGS = [
    "fakta menarik",
    "pengetahuan umum",
    "sains",
    "teknologi",
    "edukasi"
]

RETRIABLE_STATUS = (500, 502, 503, 504)
MAX_RETRIES = 6


# ==========================================
# FUNGSI BANTU
# ==========================================

def clean_text(value):
    """YouTube melarang karakter < dan > di judul/deskripsi."""

    return (
        str(value or "")
        .replace("<", "")
        .replace(">", "")
        .strip()
    )


def truncate_bytes(text, limit):
    """Deskripsi dibatasi 5000 BYTE (bukan karakter)."""

    raw = text.encode("utf-8")

    if len(raw) <= limit:
        return text

    return raw[:limit].decode("utf-8", "ignore").rstrip()


def error_reason(error):

    try:

        details = json.loads(
            error.content.decode("utf-8")
        )

        errors = details.get(
            "error", {}
        ).get("errors", [])

        if errors:
            return errors[0].get("reason", "")

    except Exception:
        pass

    return ""


def explain_http_error(error):

    reason = error_reason(error)

    messages = {
        "uploadLimitExceeded": (
            "Channel sudah mencapai BATAS UPLOAD HARIAN "
            "(bukan masalah kode). Tunggu 24 jam, verifikasi "
            "nomor telepon di youtube.com/verify, dan kurangi "
            "upload percobaan."
        ),
        "quotaExceeded": (
            "Kuota API YouTube proyek ini habis. "
            "Coba lagi setelah tengah malam waktu Pasifik."
        ),
        "youtubeSignupRequired": (
            "Akun Google ini belum punya channel YouTube."
        ),
        "forbidden": (
            "Akses ditolak. Periksa izin OAuth dan "
            "akun yang dipakai untuk refresh token."
        ),
        "authError": (
            "Autentikasi gagal. Buat ulang refresh token."
        )
    }

    return (
        "ERROR upload YouTube ["
        + (reason or str(error.resp.status))
        + "]: "
        + messages.get(reason, str(error))
    )


# ==========================================
# MEMBACA GITHUB SECRETS
# ==========================================

def get_credentials():

    client_id = os.environ.get("YOUTUBE_CLIENT_ID")
    client_secret = os.environ.get("YOUTUBE_CLIENT_SECRET")
    refresh_token = os.environ.get("YOUTUBE_REFRESH_TOKEN")

    if not all([client_id, client_secret, refresh_token]):
        sys.exit("ERROR: GitHub Secrets YouTube belum lengkap.")

    credentials = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret,
        scopes=SCOPES
    )

    credentials.refresh(Request())

    return credentials


# ==========================================
# MEMBACA NASKAH GEMINI
# ==========================================

def read_script():

    if not os.path.exists(SCRIPT_PATH):
        sys.exit("ERROR: output/script.json tidak ditemukan.")

    with open(
        SCRIPT_PATH,
        "r",
        encoding="utf-8"
    ) as file:

        data = json.load(file)

    title = clean_text(data.get("title", ""))
    description = clean_text(data.get("description", ""))
    hashtags = data.get("hashtags", [])

    if not title:
        sys.exit("ERROR: Judul dari Gemini kosong.")

    if not description:
        sys.exit("ERROR: Deskripsi dari Gemini kosong.")

    if not isinstance(hashtags, list):
        sys.exit("ERROR: Format hashtags tidak valid.")

    words = [
        str(tag).strip().lstrip("#").replace(" ", "")
        for tag in hashtags
        if str(tag).strip().lstrip("#")
    ]

    # Pastikan #shorts ada agar dikenali sebagai Shorts.
    if "shorts" not in [w.lower() for w in words]:
        words.append("shorts")

    description += "\n\n" + " ".join("#" + w for w in words)

    # Tag video = hashtag Gemini + tag bawaan (maks 500 karakter).
    tags = []
    total = 0

    for tag in words + DEFAULT_TAGS:

        key = tag.lower()

        if key in [t.lower() for t in tags]:
            continue

        if total + len(tag) + 1 > 480:
            break

        tags.append(tag)
        total += len(tag) + 1

    return (
        title[:100],
        truncate_bytes(description, 5000),
        tags
    )


# ==========================================
# PROSES UPLOAD YOUTUBE
# ==========================================

def main():

    print("================================")
    print("AI YOUTUBE AUTOMATION")
    print("================================")

    if not os.path.exists(VIDEO_PATH):
        sys.exit("ERROR: output/video.mp4 tidak ditemukan.")

    if os.path.getsize(VIDEO_PATH) == 0:
        sys.exit("ERROR: File video kosong.")

    print("Video ditemukan:", VIDEO_PATH)

    title, description, tags = read_script()

    print("\nMetadata Gemini berhasil dibaca.")
    print("Judul:", title)
    print("Deskripsi:", description[:200])
    print("Privasi:", PRIVACY)
    print("Tandai konten AI:", AI_DISCLOSURE)

    print("\nMenghubungkan ke Google OAuth...")

    try:
        credentials = get_credentials()
    except Exception as error:
        sys.exit("ERROR autentikasi Google: " + str(error))

    print("Autentikasi berhasil.")

    youtube = build(
        "youtube",
        "v3",
        credentials=credentials
    )

    body = {
        "snippet": {
            "title": title,
            "description": description,
            "categoryId": CATEGORY_ID,
            "tags": tags
        },
        "status": {
            "privacyStatus": PRIVACY,
            "selfDeclaredMadeForKids": False,
            "containsSyntheticMedia": AI_DISCLOSURE
        }
    }

    print("\nMemulai upload YouTube...")

    media = MediaFileUpload(
        VIDEO_PATH,
        mimetype="video/mp4",
        chunksize=5 * 1024 * 1024,
        resumable=True
    )

    request = youtube.videos().insert(
        part="snippet,status",
        body=body,
        media_body=media
    )

    response = None
    retry = 0

    while response is None:

        try:

            status, response = request.next_chunk()

            retry = 0

            if status:
                print(
                    "Progres upload: {:.1f}%".format(
                        status.progress() * 100
                    )
                )

        except HttpError as error:

            if (
                error.resp.status in RETRIABLE_STATUS
                and retry < MAX_RETRIES
            ):
                retry += 1

            else:
                sys.exit(explain_http_error(error))

            wait = min(60, 2 ** retry) + random.random()

            print(
                "Server error", error.resp.status,
                "- ulangi dalam", round(wait), "detik"
            )

            time.sleep(wait)

        except OSError as error:

            # Gangguan jaringan sementara.
            if retry >= MAX_RETRIES:
                sys.exit("ERROR jaringan saat upload: " + str(error))

            retry += 1

            wait = min(60, 2 ** retry) + random.random()

            print(
                "Jaringan bermasalah:", str(error),
                "- ulangi dalam", round(wait), "detik"
            )

            time.sleep(wait)

    video_id = response.get("id")

    if not video_id:
        sys.exit("ERROR: Video ID tidak ditemukan.")

    video_url = "https://www.youtube.com/watch?v=" + video_id

    actual_privacy = response.get(
        "status", {}
    ).get("privacyStatus", PRIVACY)

    result = {
        "video_id": video_id,
        "url": video_url,
        "title": title,
        "privacy": actual_privacy
    }

    with open(RESULT_PATH, "w", encoding="utf-8") as file:
        json.dump(result, file, ensure_ascii=False, indent=2)

    print("\n================================")
    print("UPLOAD BERHASIL!")
    print("================================")
    print("Judul:", title)
    print("Video ID:", video_id)
    print("Link:", video_url)
    print("Status:", actual_privacy.upper())

    if PRIVACY == "public" and actual_privacy == "private":
        print(
            "CATATAN: Diminta public tetapi YouTube "
            "menetapkan private. Kemungkinan proyek API "
            "belum diaudit; ubah manual di YouTube Studio."
        )

    print("================================")


if __name__ == "__main__":
    main()
