from dataclasses import dataclass

from app.config import settings
from app.services.ticket_image import InvalidTicketImage, sanitize_ticket_image

_ALLOWED_VIDEO_TYPES = {"video/mp4", "video/webm", "video/quicktime"}
_ALLOWED_GIF_TYPES = {"image/gif"}


class InvalidBroadcastMedia(ValueError):
    pass


@dataclass
class SanitizedMedia:
    kind: str
    data: bytes
    content_type: str
    size_bytes: int


def sanitize_broadcast_media(raw: bytes, content_type: str) -> SanitizedMedia:
    if not raw:
        raise InvalidBroadcastMedia("empty file")

    if content_type in _ALLOWED_GIF_TYPES:
        max_bytes = settings.broadcast_gif_max_mb * 1024 * 1024
        if len(raw) > max_bytes:
            raise InvalidBroadcastMedia(f"gif exceeds {settings.broadcast_gif_max_mb}MB")
        return SanitizedMedia(kind="gif", data=raw, content_type=content_type, size_bytes=len(raw))

    if content_type in _ALLOWED_VIDEO_TYPES:
        max_bytes = settings.broadcast_video_max_mb * 1024 * 1024
        if len(raw) > max_bytes:
            raise InvalidBroadcastMedia(f"video exceeds {settings.broadcast_video_max_mb}MB")
        return SanitizedMedia(kind="video", data=raw, content_type=content_type, size_bytes=len(raw))

    try:
        sanitized = sanitize_ticket_image(raw)
    except InvalidTicketImage as exc:
        raise InvalidBroadcastMedia(str(exc)) from exc
    return SanitizedMedia(kind="image", data=sanitized.data, content_type=sanitized.content_type, size_bytes=sanitized.size_bytes)
