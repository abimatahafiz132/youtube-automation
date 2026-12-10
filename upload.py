
import os
import sys

from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload


# ==========================================
# KONFIGURASI YOUTUBE
# ==========================================

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload"
]

VIDEO_PATH = "output/video.mp4"


# ==========================================
# PROSES UPLOAD VIDEO
# ==========================================

def main():

    print("================================")
    print("AI YOUTUBE AUTOMATION")
    print("Memulai proses upload video...")
    print("================================")

    # Ambil GitHub Secrets
    client_id = os.environ.get("YOUTUBE_CLIENT_ID")
    client_secret = os.environ.get("YOUTUBE_CLIENT_SECRET")
    refresh_token = os.environ.get("YOUTUBE_REFRESH_TOKEN")

    # Periksa kelengkapan Secrets
    if not client_id:
        sys.exit("ERROR: YOUTUBE_CLIENT_ID belum tersedia.")

    if not client_secret:
        sys.exit("ERROR: YOUTUBE_CLIENT_SECRET belum tersedia.")

    if not refresh_token:
        sys.exit("ERROR: YOUTUBE_REFRESH_TOKEN belum tersedia.")

    print("GitHub Secrets berhasil dibaca.")

    # Periksa file video
    if not os.path.exists(VIDEO_PATH):
        sys.exit(
            "ERROR: File video tidak ditemukan: " + VIDEO_PATH
        )

    file_size = os.path.getsize(VIDEO_PATH)

    if file_size == 0:
        sys.exit("ERROR: File video kosong.")

    print("Video ditemukan:", VIDEO_PATH)
    print("Ukuran video:", round(file_size / (1024 * 1024), 2), "MB")

    # ======================================
    # AUTENTIKASI GOOGLE OAUTH
    # ======================================

    print("Menghubungkan ke Google OAuth...")

    credentials = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret,
        scopes=SCOPES
    )

    try:
        credentials.refresh(Request())
        print("Autentikasi Google berhasil.")

    except Exception as error:
        sys.exit(
            "ERROR autentikasi Google: " + str(error)
        )

    # ======================================
    # HUBUNGKAN YOUTUBE API
    # ======================================

    print("Menghubungkan ke YouTube API...")

    youtube = build(
        "youtube",
        "v3",
        credentials=credentials
    )

    # ======================================
    # INFORMASI VIDEO
    # ======================================

    title = os.environ.get(
        "VIDEO_TITLE",
        "Video Otomatis AI"
    )

    description = os.environ.get(
        "VIDEO_DESCRIPTION",
        "Video ini dibuat secara otomatis menggunakan AI.\n\n"
        "Terima kasih telah menonton."
    )

    body = {
        "snippet": {
            "title": title[:100],
            "description": description,
            "categoryId": "27",
            "tags": [
                "edukasi",
                "AI",
                "video otomatis"
            ]
        },

        "status": {
            "privacyStatus": "private",
            "selfDeclaredMadeForKids": False
        }
    }

    # ======================================
    # PROSES UPLOAD
    # ======================================

    print("Memulai upload ke YouTube...")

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

    try:
        while response is None:

            status, response = request.next_chunk()

            if status:
                progress = status.progress() * 100

                print(
                    "Progres upload: {:.1f}%".format(progress)
                )

    except Exception as error:
        sys.exit(
            "ERROR saat upload YouTube: " + str(error)
        )

    # ======================================
    # HASIL UPLOAD
    # ======================================

    video_id = response.get("id")

    if not video_id:
        sys.exit("ERROR: YouTube tidak memberikan Video ID.")

    video_url = (
        "https://www.youtube.com/watch?v=" + video_id
    )

    print("")
    print("================================")
    print("UPLOAD BERHASIL!")
    print("================================")
    print("Judul:", title)
    print("Video ID:", video_id)
    print("Link:", video_url)
    print("Status: PRIVATE")
    print("================================")


# ==========================================
# JALANKAN PROGRAM
# ==========================================

if __name__ == "__main__":
    main()
