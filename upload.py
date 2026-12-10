
import os
import sys
import json

from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload


# ==========================================
# KONFIGURASI
# ==========================================

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload"
]

VIDEO_PATH = "output/video.mp4"
SCRIPT_PATH = "output/script.json"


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

    title = data.get("title", "").strip()
    description = data.get("description", "").strip()
    hashtags = data.get("hashtags", [])

    if not title:
        sys.exit("ERROR: Judul dari Gemini kosong.")

    if not description:
        sys.exit("ERROR: Deskripsi dari Gemini kosong.")

    if not isinstance(hashtags, list):
        sys.exit("ERROR: Format hashtags tidak valid.")

    # Gabungkan hashtag ke deskripsi
    hashtag_text = " ".join(
        str(tag).strip()
        for tag in hashtags
        if str(tag).strip()
    )

    if hashtag_text:
        description += "\n\n" + hashtag_text

    return title[:100], description[:5000]


# ==========================================
# PROSES UPLOAD YOUTUBE
# ==========================================

def main():

    print("================================")
    print("AI YOUTUBE AUTOMATION")
    print("================================")

    # Periksa file video
    if not os.path.exists(VIDEO_PATH):
        sys.exit("ERROR: output/video.mp4 tidak ditemukan.")

    if os.path.getsize(VIDEO_PATH) == 0:
        sys.exit("ERROR: File video kosong.")

    print("Video ditemukan:", VIDEO_PATH)

    # Ambil metadata Gemini
    title, description = read_script()

    print("\nMetadata Gemini berhasil dibaca.")
    print("Judul:", title)
    print("Deskripsi:", description[:200])

    # Autentikasi Google
    print("\nMenghubungkan ke Google OAuth...")

    try:
        credentials = get_credentials()
    except Exception as error:
        sys.exit("ERROR autentikasi Google: " + str(error))

    print("Autentikasi berhasil.")

    # Hubungkan YouTube
    youtube = build(
        "youtube",
        "v3",
        credentials=credentials
    )

    # Metadata video
    body = {
        "snippet": {
            "title": title,
            "description": description,
            "categoryId": "27",
            "tags": [
                "fakta menarik",
                "pengetahuan umum",
                "sains",
                "teknologi",
                "edukasi"
            ]
        },
        "status": {
            "privacyStatus": "private",
            "selfDeclaredMadeForKids": False
        }
    }

    # Upload video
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

    try:
        while response is None:

            status, response = request.next_chunk()

            if status:
                print(
                    "Progres upload: {:.1f}%".format(
                        status.progress() * 100
                    )
                )

    except Exception as error:
        sys.exit("ERROR upload YouTube: " + str(error))

    video_id = response.get("id")

    if not video_id:
        sys.exit("ERROR: Video ID tidak ditemukan.")

    video_url = (
        "https://www.youtube.com/watch?v=" + video_id
    )

    print("\n================================")
    print("UPLOAD BERHASIL!")
    print("================================")
    print("Judul:", title)
    print("Video ID:", video_id)
    print("Link:", video_url)
    print("Status: PRIVATE")
    print("================================")


if __name__ == "__main__":
    main()
