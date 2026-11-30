"""Draw the Speak Clipboard icon: a graphite clipboard whose page shows level bars in Aurora's gold.

Each size is drawn on its own (8x supersampled, then reduced) so small sizes stay crisp:
the 16 and 20 px versions drop the clip's hole and use three bars.
Writes assets/speak-clipboard.ico (16-256 px) and assets/speak-clipboard.png (256 px).
Run with any Python that has Pillow:  python make_icon.py
"""
from pathlib import Path

from PIL import Image, ImageDraw

HERE = Path(__file__).resolve().parent
ASSETS = HERE / "assets"
ICO = ASSETS / "speak-clipboard.ico"
PNG = ASSETS / "speak-clipboard.png"

GRAPHITE = (31, 36, 43, 255)   # the app's display
CLIP = (201, 207, 213, 255)    # groove grey
RIM = (74, 85, 98, 255)        # keeps the tile visible on a dark taskbar
GOLD = (232, 189, 105, 255)    # Aurora (af_heart) in Speech Studio
SIZES = (16, 20, 24, 32, 40, 48, 64, 128, 256)


def draw(size: int) -> Image.Image:
    s = 8  # supersampling factor
    n = size * s
    img = Image.new("RGBA", (n, n), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    u = n / 32  # design grid: 32 x 32 units

    # Board: a rounded tile, its top lowered to leave room for the clip.
    d.rounded_rectangle((1.5 * u, 4.5 * u, 30.5 * u, 30.5 * u), radius=6 * u, fill=GRAPHITE,
                        outline=RIM, width=max(s, round((0.8 if size <= 48 else 0.5) * u)))
    # Clip: a rounded tab across the top edge.
    d.rounded_rectangle((10 * u, 1.5 * u, 22 * u, 8 * u), radius=2.6 * u, fill=CLIP)
    if size >= 24:
        d.rounded_rectangle((14 * u, 3.2 * u, 18 * u, 5.2 * u), radius=1 * u, fill=GRAPHITE)

    # Level bars on the board, centred below the clip.
    heights = (7, 13, 18, 11, 6) if size >= 24 else (10, 17, 10)
    bar = 3.2 if size >= 24 else 4.6
    gap = 1.9 if size >= 24 else 2.6
    mid = 19.2
    if size <= 48:
        # Small sizes: bars on whole pixels, so their edges stay sharp.
        bar_px = max(1, round(bar * size / 32))
        gap_px = max(1, round(gap * size / 32))
        total_px = len(heights) * bar_px + (len(heights) - 1) * gap_px
        x_px = (size - total_px) // 2
        for h in heights:
            d.rounded_rectangle((x_px * s, (mid - h / 2) * u, (x_px + bar_px) * s, (mid + h / 2) * u),
                                radius=bar_px * s / 2, fill=GOLD)
            x_px += bar_px + gap_px
    else:
        total = len(heights) * bar + (len(heights) - 1) * gap
        x = 16 - total / 2
        for h in heights:
            d.rounded_rectangle((x * u, (mid - h / 2) * u, (x + bar) * u, (mid + h / 2) * u),
                                radius=bar / 2 * u, fill=GOLD)
            x += bar + gap
    return img.resize((size, size), Image.LANCZOS)


def main() -> None:
    ASSETS.mkdir(exist_ok=True)
    images = [draw(size) for size in SIZES]
    largest = images[-1]
    largest.save(PNG)
    largest.save(ICO, format="ICO", sizes=[(i.width, i.height) for i in images],
                 append_images=images[:-1])
    print(f"wrote {ICO} and {PNG}")


if __name__ == "__main__":
    main()
