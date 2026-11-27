import base64
import io
import math

import segno
from PIL import Image, ImageDraw, ImageFont

from app.services import branding

_IMAGE_SIZE = 1024
_QUIET_ZONE = 4
_DARK_LOW = (112, 0, 0)
_DARK_HIGH = (190, 0, 0)
_BACKGROUND = (255, 255, 255)
_WHITE = (255, 255, 255)


def _lerp(a: int, b: int, ratio: float) -> int:
    return int(a + (b - a) * ratio)


def _module_color(x: int, y: int, size: int) -> tuple[int, int, int]:
    ratio = min(max((x + y) / max((size - 1) * 2, 1), 0.0), 1.0)
    return tuple(_lerp(_DARK_LOW[index], _DARK_HIGH[index], ratio) for index in range(3))


def _finder_positions(size: int) -> tuple[tuple[int, int], ...]:
    return ((0, 0), (size - 7, 0), (0, size - 7))


def _in_finder(x: int, y: int, positions: tuple[tuple[int, int], ...]) -> bool:
    return any(fx <= x < fx + 7 and fy <= y < fy + 7 for fx, fy in positions)


def _draw_finder(draw: ImageDraw.ImageDraw, x: int, y: int, scale: int, border: int, color):
    left = (x + border) * scale
    top = (y + border) * scale
    outer = 7 * scale
    draw.rounded_rectangle(
        (left, top, left + outer - 1, top + outer - 1),
        radius=2.3 * scale,
        fill=color,
    )
    inset = scale
    draw.rounded_rectangle(
        (left + inset, top + inset, left + outer - inset - 1, top + outer - inset - 1),
        radius=1.55 * scale,
        fill=_BACKGROUND,
    )
    inner = 2 * scale
    draw.rounded_rectangle(
        (left + inner, top + inner, left + outer - inner - 1, top + outer - inner - 1),
        radius=0.85 * scale,
        fill=color,
    )


def _draw_modules(matrix, draw: ImageDraw.ImageDraw, scale: int, border: int) -> None:
    size = len(matrix)
    positions = _finder_positions(size)
    for y in range(size):
        for x in range(size):
            if not matrix[y][x] or _in_finder(x, y, positions):
                continue
            left = (x + border) * scale
            top = (y + border) * scale
            draw.rounded_rectangle(
                (left - 0.06 * scale, top - 0.06 * scale, left + scale + 0.06 * scale - 1, top + scale + 0.06 * scale - 1),
                radius=0.34 * scale,
                fill=_module_color(x, y, size),
            )
    for x, y in positions:
        _draw_finder(draw, x, y, scale, border, _module_color(x + 3, y + 3, size))


def _load_logo(logo_data: bytes | None) -> Image.Image | None:
    if not logo_data:
        return None
    try:
        image = Image.open(io.BytesIO(logo_data))
        image.load()
        return image.convert("RGBA")
    except Exception:
        return None


def _fallback_mark(size: int, brand_name: str) -> Image.Image:
    image = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(image)
    letter = next((char for char in brand_name.strip() if char.isalnum()), "T").upper()
    font = None
    for font_name in ("DejaVuSans-Bold.ttf", "LiberationSans-Bold.ttf", "Arial Bold.ttf"):
        try:
            font = ImageFont.truetype(font_name, int(size * 0.62))
            break
        except OSError:
            continue
    if font is not None:
        box = draw.textbbox((0, 0), letter, font=font)
        width = box[2] - box[0]
        height = box[3] - box[1]
        draw.text(
            ((size - width) / 2 - box[0], (size - height) / 2 - box[1]),
            letter, font=font, fill=(196, 0, 0, 255),
        )
    else:
        stem = size * 0.18
        draw.rectangle((size * 0.5 - stem / 2, size * 0.2, size * 0.5 + stem / 2, size * 0.8), fill=(196, 0, 0, 255))
        draw.rectangle((size * 0.22, size * 0.2, size * 0.78, size * 0.2 + stem), fill=(196, 0, 0, 255))
    return image


def _paste_logo(canvas: Image.Image, logo_data: bytes | None, brand_name: str) -> None:
    width, _height = canvas.size
    tile_size = int(width * 0.215)
    tile = Image.new("RGBA", (tile_size, tile_size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(tile)
    draw.rounded_rectangle(
        (0, 0, tile_size - 1, tile_size - 1),
        radius=int(tile_size * 0.24),
        fill=_WHITE,
    )
    padding = int(tile_size * 0.14)
    inner = tile_size - padding * 2
    logo = _load_logo(logo_data) or _fallback_mark(inner, brand_name)
    logo.thumbnail((inner, inner), Image.LANCZOS)
    tile.alpha_composite(
        logo,
        ((tile_size - logo.width) // 2, (tile_size - logo.height) // 2),
    )
    x = (width - tile_size) // 2
    y = (width - tile_size) // 2
    canvas.alpha_composite(tile, (x, y))


def generate_qr_png(data: str, *, logo_data: bytes | None = None, brand_name: str | None = None) -> bytes:
    if not data:
        raise ValueError("qr_data_required")
    qr = segno.make_qr(data, error="h")
    matrix = qr.matrix
    modules = len(matrix) + _QUIET_ZONE * 2
    scale = max(_IMAGE_SIZE // modules, 8)
    side = modules * scale
    image = Image.new("RGBA", (side, side), (*_BACKGROUND, 255))
    draw = ImageDraw.Draw(image)
    _draw_modules(matrix, draw, scale, _QUIET_ZONE)
    cached_logo, cached_name = branding.get_qr_brand_assets()
    _paste_logo(image, logo_data if logo_data is not None else cached_logo, brand_name or cached_name)
    buffer = io.BytesIO()
    image.convert("RGB").save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def generate_qr_png_b64(data: str) -> str:
    return base64.b64encode(generate_qr_png(data)).decode()
