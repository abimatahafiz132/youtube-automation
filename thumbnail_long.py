
import json
import textwrap
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont, ImageEnhance


# ==========================================
# KONFIGURASI
# ==========================================

OUTPUT = Path("output")
SCRIPT_FILE = OUTPUT / "long_script.json"
VISUAL_DIR = OUTPUT / "long_visuals"
THUMBNAIL_FILE = OUTPUT / "thumbnail_long.jpg"

WIDTH = 1280
HEIGHT = 720


# ==========================================
# FONT
# ==========================================

def load_font(size):

    possible_fonts = [
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation2/LiberationSans-Bold.ttf"
    ]

    for font_path in possible_fonts:

        if Path(font_path).exists():
            return ImageFont.truetype(
                font_path,
                size
            )

    return ImageFont.load_default()


# ==========================================
# MEMILIH GAMBAR
# ==========================================

def get_background():

    images = sorted(
        VISUAL_DIR.glob("*.jpg")
    )

    if not images:
        images = sorted(
            VISUAL_DIR.glob("*.png")
        )

    if not images:
        raise RuntimeError(
            "Gambar visual tidak ditemukan."
        )

    # Gunakan gambar pertama sebagai latar.
    return Image.open(images[0]).convert("RGB")


# ==========================================
# MEMBUAT LATAR THUMBNAIL
# ==========================================

def prepare_background(image):

    image = ImageOps.fit(
        image,
        (WIDTH, HEIGHT),
        method=Image.Resampling.LANCZOS,
        centering=(0.5, 0.5)
    )

    image = ImageEnhance.Color(
        image
    ).enhance(1.15)

    image = ImageEnhance.Contrast(
        image
    ).enhance(1.12)

    return image


# ==========================================
# MEMBUAT GRADIENT GELAP
# ==========================================

def add_gradient(image):

    overlay = Image.new(
        "RGBA",
        (WIDTH, HEIGHT),
        (0, 0, 0, 0)
    )

    pixels = overlay.load()

    for y in range(HEIGHT):

        alpha = int(
            35 + 175 * (y / HEIGHT)
        )

        for x in range(WIDTH):

            pixels[x, y] = (
                0, 0, 0, alpha
            )

    return Image.alpha_composite(
        image.convert("RGBA"),
        overlay
    )


# ==========================================
# MEMBUAT JUDUL
# ==========================================

def create_title():

    with open(
        SCRIPT_FILE,
        "r",
        encoding="utf-8"
    ) as file:

        script = json.load(file)

    title = script.get(
        "title",
        "FAKTA MENARIK DUNIA"
    )

    title = " ".join(title.split())

    # Batasi agar thumbnail tidak terlalu penuh.
    if len(title) > 65:

        words = title.split()
        shortened = ""

        for word in words:

            candidate = (
                shortened + " " + word
            ).strip()

            if len(candidate) > 58:
                break

            shortened = candidate

        title = shortened

    return title.upper()


# ==========================================
# MENGGAMBAR TEKS
# ==========================================

def draw_title(image, title):

    draw = ImageDraw.Draw(image)

    font_size = 76
    font = load_font(font_size)

    max_width = 1120

    # Mengatur ukuran huruf jika terlalu panjang.
    while draw.textbbox(
        (0, 0),
        title,
        font=font,
        stroke_width=2
    )[2] > max_width and font_size > 42:

        font_size -= 3
        font = load_font(font_size)

    words = title.split()
    lines = []
    current = ""

    for word in words:

        candidate = (
            current + " " + word
        ).strip()

        if draw.textbbox(
            (0, 0),
            candidate,
            font=font,
            stroke_width=2
        )[2] <= max_width:

            current = candidate

        else:

            if current:
                lines.append(current)

            current = word

    if current:
        lines.append(current)

    lines = lines[:3]

    line_height = font_size + 18

    total_height = (
        len(lines) * line_height
    )

    start_y = HEIGHT - total_height - 100

    for line in lines:

        bbox = draw.textbbox(
            (0, 0),
            line,
            font=font,
            stroke_width=3
        )

        text_width = bbox[2] - bbox[0]

        x = (WIDTH - text_width) // 2

        # Bayangan teks.
        draw.text(
            (x + 5, start_y + 5),
            line,
            font=font,
            fill=(0, 0, 0, 220),
            stroke_width=5,
            stroke_fill=(0, 0, 0)
        )

        # Teks utama.
        draw.text(
            (x, start_y),
            line,
            font=font,
            fill=(255, 255, 255, 255),
            stroke_width=2,
            stroke_fill=(0, 0, 0, 255)
        )

        start_y += line_height


# ==========================================
# PROGRAM UTAMA
# ==========================================

def main():

    print("=" * 50)
    print("AI LONG VIDEO THUMBNAIL GENERATOR")
    print("=" * 50)

    OUTPUT.mkdir(exist_ok=True)

    background = get_background()

    background = prepare_background(
        background
    )

    background = add_gradient(
        background
    )

    title = create_title()

    print("Judul thumbnail:", title)

    draw_title(
        background,
        title
    )

    background.convert("RGB").save(
        THUMBNAIL_FILE,
        "JPEG",
        quality=92,
        optimize=True
    )

    print(
        "Thumbnail berhasil:",
        THUMBNAIL_FILE
    )

    print("Ukuran:", WIDTH, "x", HEIGHT)


if __name__ == "__main__":
    # Import di sini agar pesan error lebih jelas.
    from PIL import ImageOps
    main()
