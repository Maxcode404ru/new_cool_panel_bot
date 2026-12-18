from dataclasses import dataclass
from io import BytesIO

from PIL import Image, UnidentifiedImageError

from app.config import settings

_ALLOWED_FORMATS = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}
_MAX_PIXELS = 40_000_000
_MAX_SIDE = 4096


class InvalidTicketImage(ValueError):
    pass


@dataclass
class SanitizedImage:
    data: bytes
    content_type: str
    size_bytes: int


def sanitize_ticket_image(raw: bytes) -> SanitizedImage:
    max_bytes = settings.ticket_image_max_mb * 1024 * 1024
    if len(raw) > max_bytes:
        raise InvalidTicketImage(f"image exceeds {settings.ticket_image_max_mb}MB")
    if not raw:
        raise InvalidTicketImage("empty file")

    try:
        probe = Image.open(BytesIO(raw))
        probe.verify()
    except (UnidentifiedImageError, OSError, ValueError):
        raise InvalidTicketImage("not a valid image")

    if probe.format not in _ALLOWED_FORMATS:
        raise InvalidTicketImage(f"unsupported image format: {probe.format}")

    width, height = probe.size
    if width * height > _MAX_PIXELS:
        raise InvalidTicketImage("image dimensions too large")

    try:
        img = Image.open(BytesIO(raw))
        img.load()
    except (UnidentifiedImageError, OSError, ValueError):
        raise InvalidTicketImage("failed to decode image")

    source_format = img.format
    img.thumbnail((_MAX_SIDE, _MAX_SIDE))

    out = BytesIO()
    if source_format == "PNG" and img.mode in ("RGBA", "LA", "P"):
        img = img.convert("RGBA")
        img.save(out, format="PNG", optimize=True)
        content_type = "image/png"
    elif source_format == "WEBP":
        img = img.convert("RGBA") if img.mode in ("RGBA", "LA") else img.convert("RGB")
        img.save(out, format="WEBP", quality=85)
        content_type = "image/webp"
    else:
        img = img.convert("RGB")
        img.save(out, format="JPEG", quality=85)
        content_type = "image/jpeg"

    sanitized = out.getvalue()
    if len(sanitized) > max_bytes:
        raise InvalidTicketImage(f"image exceeds {settings.ticket_image_max_mb}MB after re-encoding")
    return SanitizedImage(data=sanitized, content_type=content_type, size_bytes=len(sanitized))
