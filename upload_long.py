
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

VIDEO_PATH = "output/video_long.mp4"
SCRIPT_PATH = "output/long_script.json"
THUMBNAIL_PATH = "output/thumbnail_long.jpg"
RESULT_PATH = "output/upload_result_long.json"

PRIVACY = os.environ.get(
    "YOUTUBE_PRIVACY", "private"
).strip().lower()

if PRIVACY not in ("private", "unlisted", "public"):
    PRIVACY = "private"

AI_DISCLOSURE = os.environ.get(
    "YOUTUBE_AI_DISCLOSURE", "true"
).strip().lower() != "false"

CATEGORY_ID = "27"

DEFAULT_TAGS = [
    "dokumenter",
    "edukasi",
    "pengetahuan umum",
    "sains",
    "teknologi",
    "fakta menarik"
]

RETRIABLE_STATUS = (500, 502, 503, 504)
MAX_RETRIES = 6


# ==========================================
# MEMBACA SECRETS
# ==========================================

def get_credentials():

    client_id = os.environ.get("YOUTUBE_CLIENT_ID")
    client_secret = os.environ.get("YOUTUBE_CLIENT_SECRET")
    refresh_token = os.environ.get("YOUTUBE_REFRESH_TOKEN")

    if not all([
        client_id,
        client_secret,
        refresh_token
    ]):
        sys.exit(
            "ERROR: GitHub Secrets YouTube belum lengkap."
        )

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
# MEMBACA NASKAH
# ==========================================

def clean_text(value):

    return (
        str(value or "")
        .replace("<", "")
        .replace(">", "")
        .strip()
    )


def read_script():

    if not os.path.exists(SCRIPT_PATH):
        sys.exit(
            "ERROR: long_script.json tidak ditemukan."
        )

    with open(
        SCRIPT_PATH,
        "r",
        encoding="utf-8"
    ) as file:

        data = json.load(file)

    title = clean_text(
        data.get("title", "")
    )

    if not title:
        sys.exit(
            "ERROR: Judul video kosong."
        )

    chapters = data.get("chapters", [])

    if not chapters:
        sys.exit(
            "ERROR: Bab naskah tidak ditemukan."
        )

    summaries = []

    for chapter in chapters:

        chapter_title = clean_text(
            chapter.get("chapter_title", "")
        )

        summary = clean_text(
            chapter.get("chapter_summary", "")
        )

        if summary:

            summaries.append(
                chapter_title + "\n" + summary
            )

    description = (
        title
        + "\n\n"
        + "\n\n".join(summaries)
        + "\n\nVideo edukasi dokumenter "
        "yang dibuat dengan bantuan AI."
        + "\n\n#dokumenter #edukasi #pengetahuan"
    )

    tags = DEFAULT_TAGS.copy()

    return (
        title[:100],
        description.encode("utf-8")[:4900].decode(
            "utf-8", "ignore"
        ),
        tags
    )


# ==========================================
# MENJELASKAN ERROR YOUTUBE
# ==========================================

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


def explain_error(error):

    reason = error_reason(error)

    messages = {
        "uploadLimitExceeded": (
            "Channel mencapai batas upload harian. "
            "Tunggu hingga batas pulih."
        ),
        "quotaExceeded": (
            "Kuota API YouTube habis."
        ),
        "forbidden": (
            "Akses ditolak. Periksa izin OAuth."
        ),
        "authError": (
            "Autentikasi gagal. Periksa refresh token."
        )
    }

    return (
        "ERROR YouTube ["
        + (reason or str(error.resp.status))
        + "]: "
        + messages.get(reason, str(error))
    )


# ==========================================
# UPLOAD VIDEO
# ==========================================

def upload_video(youtube, title, description, tags):

    print("\nMemulai upload video panjang...")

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
                raise RuntimeError(
                    explain_error(error)
                )

            wait = min(60, 2 ** retry) + random.random()

            print(
                "Server bermasalah. Retry dalam",
                round(wait),
                "detik."
            )

            time.sleep(wait)

        except OSError as error:

            if retry >= MAX_RETRIES:
                raise RuntimeError(
                    "Gangguan jaringan: " + str(error)
                )

            retry += 1

            wait = min(60, 2 ** retry) + random.random()

            print(
                "Jaringan bermasalah. Retry dalam",
                round(wait),
                "detik."
            )

            time.sleep(wait)

    video_id = response.get("id")

    if not video_id:
        raise RuntimeError(
            "YouTube tidak memberikan Video ID."
        )

    return video_id


# ==========================================
# UPLOAD THUMBNAIL
# ==========================================

def upload_thumbnail(youtube, video_id):

    if not os.path.exists(THUMBNAIL_PATH):

        print(
            "PERINGATAN: Thumbnail tidak ditemukan."
        )

        return False

    print("\nMemasang thumbnail YouTube...")

    media = MediaFileUpload(
        THUMBNAIL_PATH,
        mimetype="image/jpeg",
        resumable=False
    )

    try:

        youtube.thumbnails().set(
            videoId=video_id,
            media_body=media
        ).execute()

        print("Thumbnail berhasil dipasang.")

        return True

    except HttpError as error:

        print(
            "PERINGATAN: Video sudah terupload, "
            "tetapi thumbnail gagal dipasang."
        )

        print(explain_error(error))

        return False


# ==========================================
# PROGRAM UTAMA
# ==========================================

def main():

    print("=" * 50)
    print("AI YOUTUBE LONG VIDEO UPLOADER")
    print("=" * 50)

    os.makedirs("output", exist_ok=True)

    if not os.path.exists(VIDEO_PATH):
        sys.exit(
            "ERROR: video_long.mp4 tidak ditemukan."
        )

    if os.path.getsize(VIDEO_PATH) == 0:
        sys.exit(
            "ERROR: File video kosong."
        )

    print("Video:", VIDEO_PATH)

    title, description, tags = read_script()

    print("Judul:", title)
    print("Privasi:", PRIVACY)
    print("Konten AI:", AI_DISCLOSURE)

    print("\nMenghubungkan ke Google OAuth...")

    try:

        credentials = get_credentials()

        youtube = build(
            "youtube",
            "v3",
            credentials=credentials
        )

    except Exception as error:

        sys.exit(
            "ERROR autentikasi Google: " + str(error)
        )

    print("Autentikasi berhasil.")

    try:

        video_id = upload_video(
            youtube,
            title,
            description,
            tags
        )

    except Exception as error:

        sys.exit(str(error))

    video_url = (
        "https://www.youtube.com/watch?v="
        + video_id
    )

    print("\nVIDEO BERHASIL DIUPLOAD!")
    print("Video ID:", video_id)
    print("Link:", video_url)

    # Thumbnail dilakukan setelah upload video.
    thumbnail_success = upload_thumbnail(
        youtube,
        video_id
    )

    result = {
        "video_id": video_id,
        "url": video_url,
        "title": title,
        "privacy": PRIVACY,
        "thumbnail_uploaded": thumbnail_success
    }

    with open(
        RESULT_PATH,
        "w",
        encoding="utf-8"
    ) as file:

        json.dump(
            result,
            file,
            ensure_ascii=False,
            indent=2
        )

    print("\n================================")
    print("PROSES SELESAI")
    print("Video:", video_url)
    print(
        "Thumbnail:",
        "Berhasil" if thumbnail_success else "Belum berhasil"
    )
    print("================================")


if __name__ == "__main__":
    main()
