
import json
import os
import asyncio
import subprocess
import edge_tts

os.makedirs("output", exist_ok=True)

with open("output/script.json", encoding="utf-8") as f:
    data = json.load(f)

text = data["narration"]

async def create_voice():
    voice = edge_tts.Communicate(
        text,
        "id-ID-ArdiNeural"
    )
    await voice.save("output/narration.mp3")

asyncio.run(create_voice())

# Buat latar video sederhana menggunakan FFmpeg.
# Video ini memiliki teks judul dan latar gelap.
title = data["title"]

with open("output/title.txt", "w", encoding="utf-8") as f:
    f.write(title)

# Buat subtitle dari narasi.
with open("output/narration.txt", "w", encoding="utf-8") as f:
    f.write(text)

# Gunakan video latar sederhana.
command = [
    "ffmpeg",
    "-y",
    "-f", "lavfi",
    "-i", "color=c=0x101b35:s=1080x1920:r=30",
    "-i", "output/narration.mp3",
    "-vf",
    "drawtext=fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf:"
    "textfile=output/title.txt:"
    "fontcolor=white:fontsize=65:"
    "x=(w-text_w)/2:y=(h-text_h)/2:"
    "box=1:boxcolor=0x263d65@0.9:boxborderw=35",
    "-c:v", "libx264",
    "-preset", "ultrafast",
    "-pix_fmt", "yuv420p",
    "-c:a", "aac",
    "-b:a", "128k",
    "-shortest",
    "-movflags", "+faststart",
    "output/video.mp4"
]

subprocess.run(command, check=True)

print("Video berhasil dibuat!")
