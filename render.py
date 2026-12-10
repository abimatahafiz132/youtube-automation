
import json
import os
import asyncio
import subprocess
import textwrap
import edge_tts

os.makedirs("output", exist_ok=True)

with open("output/script.json", encoding="utf-8") as f:
    data = json.load(f)

title = data["title"]
narration = data["narration"]

# Buat suara narasi
async def create_voice():
    voice = edge_tts.Communicate(
        narration,
        "id-ID-ArdiNeural"
    )
    await voice.save("output/narration.mp3")

asyncio.run(create_voice())

# Bungkus judul agar tidak terpotong
wrapped_title = textwrap.fill(title, width=23)

with open("output/title.txt", "w", encoding="utf-8") as f:
    f.write(wrapped_title)

# Render video vertikal
command = [
    "ffmpeg", "-y",
    "-f", "lavfi",
    "-i", "color=c=0x101b35:s=1080x1920:r=30",
    "-i", "output/narration.mp3",
    "-vf",
    "drawtext="
    "fontfile=/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf:"
    "textfile=output/title.txt:"
    "fontcolor=white:"
    "fontsize=58:"
    "line_spacing=25:"
    "x=(w-text_w)/2:"
    "y=(h-text_h)/2:"
    "box=1:"
    "boxcolor=0x263d65@0.95:"
    "boxborderw=45",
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

print("Video berhasil diperbaiki!")
