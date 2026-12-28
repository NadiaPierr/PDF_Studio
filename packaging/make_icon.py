"""Draw src/app_icon.ico. Run again only to change the icon."""

from pathlib import Path

from PIL import Image, ImageDraw


def draw(size):
    scale = 8
    unit = size * scale / 32
    image = Image.new("RGBA", (size * scale, size * scale))
    pen = ImageDraw.Draw(image)

    def points(*pairs):
        return [(x * unit, y * unit) for x, y in pairs]

    pen.rounded_rectangle((unit, unit, 31 * unit, 31 * unit), 7 * unit, fill="#0A6170")
    pen.polygon(points((9, 6), (18.5, 6), (24, 11.5), (24, 26), (9, 26)), fill="white")
    pen.polygon(points((18.5, 6), (24, 11.5), (18.5, 11.5)), fill="#86D3DF")
    # Details smaller than a pixel only blur the small sizes.
    lines = ((15, 21), (19, 18)) if size < 32 else ((14.5, 21), (18, 21), (21.5, 17))
    for y, right in lines:
        pen.rounded_rectangle(
            (12 * unit, (y - 0.9) * unit, right * unit, (y + 0.9) * unit), 0.9 * unit,
            fill="#0A6170",
        )
    return image.resize((size, size), Image.LANCZOS)


if __name__ == "__main__":
    pictures = [draw(size) for size in (256, 128, 64, 48, 32, 24, 20, 16)]
    target = Path(__file__).resolve().parents[1] / "src" / "app_icon.ico"
    pictures[0].save(
        target, sizes=[picture.size for picture in pictures], append_images=pictures[1:]
    )
