
import os
import glob
import sys

from google.oauth2.credentials import Credentials
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.http import MediaFileUpload

SCOPES = ["https://www.googleapis.com/auth/youtube.upload"]

def main():
    client_id = os.environ.get("YOUTUBE_CLIENT_ID")
    client_secret = os.environ.get("YOUTUBE_CLIENT_SECRET")
    refresh_token = os.environ.get("YOUTUBE_REFRESH_TOKEN")

    if not all([client_id, client_secret, refresh_token]):
        sys.exit("ERROR: YouTube OAuth secrets belum lengkap.")

    # Cari file video hasil render
    videos = glob.glob("output/*.mp4")

    if len(videos) == 0:
        sys.exit("ERROR: Tidak ditemukan video MP4 di folder output.")

    if len(videos) > 1:
        sys.exit("ERROR: Ada lebih dari satu MP4. Perlu tentukan video yang akan diunggah.")

    video_path = videos[0]
    print("Video ditemukan:", video_path)

    # Autentikasi menggunakan Refresh Token
    credentials = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret,
        scopes=SCOPES
    )

    credentials.refresh(Request())

    youtube = build(
        "youtube",
        "v3",
        credentials=credentials
    )

    # Metadata uji coba
    title = os.environ.get(
        "VIDEO_TITLE",
        "Video Otomatis - Uji Coba"
    )

    description = os.environ.get(
        "VIDEO_DESCRIPTION",
        "Video dibuat otomatis menggunakan AI."
    )

    body = {
        "snippet": {
            "title": title,
            "description": description,
            "categoryId": "27",
            "tags": ["edukasi", "AI", "otomatis"]
        },
        "status": {
            "privacyStatus": "private",
            "selfDeclaredMadeForKids": False
        }
    }

    media = MediaFileUpload(
        video_path,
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

    while response is None:
        status, response = request.next_chunk()

        if status:
            print("Progres upload: {:.1f}%".format(
                status.progress() * 100
            ))

    video_id = response["id"]

    print("UPLOAD BERHASIL!")
    print("Video ID:", video_id)
    print("Tautan:", "https://www.youtube.com/watch?v=" + video_id)
    print("Status: PRIVATE")

if __name__ == "__main__":
    main()
