import base64
import io
import math

import segno
from PIL import Image, ImageDraw, ImageFilter, ImageFont, ImageOps

from app.services import branding

_IMAGE_SIZE = 4096
_QUIET_ZONE = 4
_LIGHT_BACKGROUND = (255, 255, 255)
_LIGHT_FOREGROUND = (0, 0, 0)
_DARK_BACKGROUND = (0, 0, 0)
_DARK_FOREGROUND = (255, 255, 255)
_THEMES = {
    "light": (_LIGHT_BACKGROUND, _LIGHT_FOREGROUND),
    "dark": (_DARK_BACKGROUND, _DARK_FOREGROUND),
}
_LOGO_PADDING_RATIO = 0.16
_MODULE_RADIUS = 0.30
_SUPERSAMPLE = 1
_MASK_BLUR_RADIUS = 0.6


def _theme_colors(theme: str) -> tuple[tuple[int, int, int], tuple[int, int, int]]:
    try:
        return _THEMES[theme]
    except KeyError:
        raise ValueError("invalid_qr_theme") from None


def _finder_positions(size: int) -> tuple[tuple[int, int], ...]:
    return ((0, 0), (size - 7, 0), (0, size - 7))


def _in_finder(x: int, y: int, positions: tuple[tuple[int, int], ...]) -> bool:
    return any(fx <= x < fx + 7 and fy <= y < fy + 7 for fx, fy in positions)


def _draw_finder(
    draw: ImageDraw.ImageDraw,
    x: int,
    y: int,
    scale: int,
    border: int,
    foreground: tuple[int, int, int],
    background: tuple[int, int, int],
) -> None:
    left = (x + border) * scale
    top = (y + border) * scale
    outer = 7 * scale
    draw.rounded_rectangle(
        (left, top, left + outer - 1, top + outer - 1),
        radius=1.45 * scale,
        fill=foreground,
    )
    inset = scale
    draw.rounded_rectangle(
        (left + inset, top + inset, left + outer - inset - 1, top + outer - inset - 1),
        radius=1.05 * scale,
        fill=background,
    )
    inner = 2 * scale
    draw.rounded_rectangle(
        (left + inner, top + inner, left + outer - inner - 1, top + outer - inner - 1),
        radius=0.5 * scale,
        fill=foreground,
    )


def _make_qr(data: str):
    code = segno.make_qr(data, error="h")
    if code.version == 1:
        code = segno.make_qr(data, error="h", version=2)
    return code


def _logo_zone_modules(size: int) -> int:
    return 9 if size >= 29 else 7


def _logo_zone_bounds(
    size: int, scale: int, border: int, zone_modules: int
) -> tuple[int, int, int, int]:
    start = (size - zone_modules) // 2
    left = (start + border) * scale
    top = (start + border) * scale
    return (left, top, left + zone_modules * scale, top + zone_modules * scale)


def _boundary_edges(dark: set[tuple[int, int]]) -> set[tuple[tuple[int, int], tuple[int, int]]]:
    edges = set()
    for x, y in dark:
        if (x, y - 1) not in dark:
            edges.add(((x, y), (x + 1, y)))
        if (x + 1, y) not in dark:
            edges.add(((x + 1, y), (x + 1, y + 1)))
        if (x, y + 1) not in dark:
            edges.add(((x + 1, y + 1), (x, y + 1)))
        if (x - 1, y) not in dark:
            edges.add(((x, y + 1), (x, y)))
    return edges


def _turn_priority(
    incoming: tuple[int, int], outgoing: tuple[int, int]
) -> int:
    cross = incoming[0] * outgoing[1] - incoming[1] * outgoing[0]
    dot = incoming[0] * outgoing[0] + incoming[1] * outgoing[1]
    if cross > 0:
        return 0
    if cross == 0 and dot > 0:
        return 1
    if cross < 0:
        return 2
    return 3


def _trace_loops(dark: set[tuple[int, int]]) -> list[list[tuple[int, int]]]:
    edges = _boundary_edges(dark)
    outgoing: dict[tuple[int, int], list[tuple[int, int]]] = {}
    for start, end in edges:
        outgoing.setdefault(start, []).append(end)
    unused = set(edges)
    loops: list[list[tuple[int, int]]] = []
    while unused:
        start = next(iter(unused))
        edge = start
        loop: list[tuple[int, int]] = []
        closed = False
        while True:
            current, following = edge
            loop.append(current)
            unused.discard(edge)
            candidates = [
                end
                for end in outgoing.get(following, [])
                if (following, end) in unused or (following, end) == start
            ]
            if not candidates:
                break
            incoming = (following[0] - current[0], following[1] - current[1])
            candidates.sort(
                key=lambda end: _turn_priority(
                    incoming, (end[0] - following[0], end[1] - following[1])
                )
            )
            edge = (following, candidates[0])
            if edge == start:
                closed = True
                break
        if closed:
            loops.append(loop)
    return loops


def _simplify_loop(loop: list[tuple[int, int]]) -> list[tuple[int, int]]:
    points: list[tuple[int, int]] = []
    for point in loop:
        if not points or points[-1] != point:
            points.append(point)
    if len(points) > 1 and points[0] == points[-1]:
        points.pop()
    result: list[tuple[int, int]] = []
    for index, point in enumerate(points):
        previous = points[index - 1]
        following = points[(index + 1) % len(points)]
        cross = (point[0] - previous[0]) * (following[1] - point[1]) - (
            point[1] - previous[1]
        ) * (following[0] - point[0])
        if cross != 0:
            result.append(point)
    return result


def _signed_area(loop: list[tuple[int, int]]) -> float:
    total = 0
    for index, point in enumerate(loop):
        following = loop[(index + 1) % len(loop)]
        total += point[0] * following[1] - following[0] * point[1]
    return total / 2


def _rounded_loop(loop: list[tuple[int, int]], radius: float) -> list[tuple[float, float]]:
    result: list[tuple[float, float]] = []
    count = len(loop)
    for index, vertex in enumerate(loop):
        previous = loop[index - 1]
        following = loop[(index + 1) % count]
        dx1 = vertex[0] - previous[0]
        dy1 = vertex[1] - previous[1]
        dx2 = following[0] - vertex[0]
        dy2 = following[1] - vertex[1]
        length1 = math.hypot(dx1, dy1)
        length2 = math.hypot(dx2, dy2)
        r = min(radius, length1 / 2, length2 / 2)
        u1 = (dx1 / length1, dy1 / length1)
        u2 = (dx2 / length2, dy2 / length2)
        tangent1 = (vertex[0] - u1[0] * r, vertex[1] - u1[1] * r)
        tangent2 = (vertex[0] + u2[0] * r, vertex[1] + u2[1] * r)
        center = (
            vertex[0] - u1[0] * r + u2[0] * r,
            vertex[1] - u1[1] * r + u2[1] * r,
        )
        angle1 = math.atan2(tangent1[1] - center[1], tangent1[0] - center[0])
        angle2 = math.atan2(tangent2[1] - center[1], tangent2[0] - center[0])
        sweep = (angle2 - angle1 + math.pi) % (2 * math.pi) - math.pi
        steps = 8
        for step in range(steps + 1):
            angle = angle1 + sweep * step / steps
            result.append(
                (
                    center[0] + r * math.cos(angle),
                    center[1] + r * math.sin(angle),
                )
            )
    return result


def _draw_modules(
    canvas: Image.Image,
    matrix,
    scale: int,
    border: int,
    foreground: tuple[int, int, int],
    zone_modules: int,
) -> None:
    size = len(matrix)
    positions = _finder_positions(size)
    zone_start = (size - zone_modules) // 2
    zone_end = zone_start + zone_modules
    dark = set()
    for y in range(size):
        for x in range(size):
            if not matrix[y][x] or _in_finder(x, y, positions):
                continue
            if zone_start <= x < zone_end and zone_start <= y < zone_end:
                continue
            dark.add((x, y))

    # Trace the union boundary so adjacent modules form one continuous shape.
    loops = [_simplify_loop(loop) for loop in _trace_loops(dark)]
    loops = [loop for loop in loops if len(loop) >= 4]
    loops.sort(key=lambda loop: abs(_signed_area(loop)), reverse=True)

    mask = Image.new("L", (canvas.width * _SUPERSAMPLE, canvas.height * _SUPERSAMPLE), 0)
    mask_draw = ImageDraw.Draw(mask)
    for loop in loops:
        points = _rounded_loop(loop, _MODULE_RADIUS)
        scaled = [
            (
                (point[0] + border) * scale * _SUPERSAMPLE,
                (point[1] + border) * scale * _SUPERSAMPLE,
            )
            for point in points
        ]
        mask_draw.polygon(scaled, fill=255 if _signed_area(loop) > 0 else 0)
    for x, y in positions:
        _draw_finder(
            mask_draw,
            x,
            y,
            scale * _SUPERSAMPLE,
            border,
            255,
            0,
        )
    zone_left = (zone_start + border) * scale * _SUPERSAMPLE
    zone_top = (zone_start + border) * scale * _SUPERSAMPLE
    zone_right = (zone_end + border) * scale * _SUPERSAMPLE
    zone_bottom = (zone_end + border) * scale * _SUPERSAMPLE
    mask_draw.rectangle(
        (zone_left, zone_top, zone_right - 1, zone_bottom - 1),
        fill=0,
    )
    mask = mask.filter(ImageFilter.GaussianBlur(_MASK_BLUR_RADIUS))
    mask = mask.resize(canvas.size, Image.Resampling.LANCZOS)
    canvas.paste(foreground, (0, 0), mask)


def _load_logo(logo_data: bytes | None) -> Image.Image | None:
    if not logo_data:
        return None
    try:
        image = Image.open(io.BytesIO(logo_data))
        image.load()
        return image.convert("RGBA")
    except Exception:
        return None


def _logo_mask(image: Image.Image) -> Image.Image | None:
    image = image.convert("RGBA")
    alpha = image.getchannel("A")
    if alpha.getextrema()[0] < 250:
        mask = alpha
    else:
        mask = ImageOps.invert(ImageOps.grayscale(image.convert("RGB")))
        mask = ImageOps.autocontrast(mask, cutoff=1)
        mask = mask.point(lambda value: 255 if value >= 64 else 0)
    bbox = mask.getbbox()
    if bbox is None:
        return None
    return mask.crop(bbox)


def _fallback_mark(size: int, brand_name: str, color: tuple[int, int, int]) -> Image.Image:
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
            letter,
            font=font,
            fill=(*color, 255),
        )
    else:
        stem = size * 0.18
        draw.rectangle(
            (size * 0.5 - stem / 2, size * 0.2, size * 0.5 + stem / 2, size * 0.8),
            fill=(*color, 255),
        )
        draw.rectangle(
            (size * 0.22, size * 0.2, size * 0.78, size * 0.2 + stem),
            fill=(*color, 255),
        )
    return image


def _monochrome_mark(
    logo_data: bytes | None,
    brand_name: str,
    size: int,
    color: tuple[int, int, int],
) -> Image.Image:
    logo = _load_logo(logo_data)
    if logo is not None:
        mask = _logo_mask(logo)
        if mask is not None:
            mask.thumbnail((size, size), Image.Resampling.LANCZOS)
            mark = Image.new("RGBA", mask.size, (*color, 0))
            mark.putalpha(mask)
            return mark
    return _fallback_mark(size, brand_name, color)


def _paste_logo(
    canvas: Image.Image,
    logo_data: bytes | None,
    brand_name: str,
    zone_bounds: tuple[int, int, int, int],
    background: tuple[int, int, int],
    foreground: tuple[int, int, int],
) -> None:
    left, top, right, bottom = zone_bounds
    zone_width = right - left
    draw = ImageDraw.Draw(canvas)
    draw.rectangle(
        (left, top, right - 1, bottom - 1),
        fill=background,
    )
    padding = int(zone_width * _LOGO_PADDING_RATIO)
    inner = max(zone_width - padding * 2, 1)
    mark = _monochrome_mark(logo_data, brand_name, inner, foreground)
    x = left + (zone_width - mark.width) // 2
    y = top + (zone_width - mark.height) // 2
    canvas.paste(mark, (x, y), mark)


def generate_qr_png(
    data: str,
    *,
    theme: str = "light",
    logo_data: bytes | None = None,
    brand_name: str | None = None,
) -> bytes:
    if not data:
        raise ValueError("qr_data_required")
    background, foreground = _theme_colors(theme)
    qr = _make_qr(data)
    matrix = qr.matrix
    size = len(matrix)
    modules = size + _QUIET_ZONE * 2
    scale = max(_IMAGE_SIZE // modules, 8)
    side = modules * scale
    image = Image.new("RGB", (side, side), background)
    zone_modules = _logo_zone_modules(size)
    zone_bounds = _logo_zone_bounds(size, scale, _QUIET_ZONE, zone_modules)
    _draw_modules(image, matrix, scale, _QUIET_ZONE, foreground, zone_modules)
    cached_logo, cached_name = branding.get_qr_brand_assets()
    _paste_logo(
        image,
        logo_data if logo_data is not None else cached_logo,
        brand_name or cached_name,
        zone_bounds,
        background,
        foreground,
    )
    buffer = io.BytesIO()
    image.save(buffer, format="PNG", optimize=True)
    return buffer.getvalue()


def generate_qr_png_b64(data: str, *, theme: str = "light") -> str:
    return base64.b64encode(generate_qr_png(data, theme=theme)).decode()
