import asyncio
import http.client
import io
import ipaddress
import socket
import ssl
import time
from dataclasses import dataclass
from urllib.parse import urljoin, urlsplit

from PIL import Image, ImageOps, UnidentifiedImageError

from app.models import Plan


MAX_SOURCE_BYTES = 2 * 1024 * 1024
MAX_OUTPUT_BYTES = 8 * 1024 * 1024
MAX_PIXELS = 4_000_000
MAX_REDIRECTS = 3
MAX_FETCH_SECONDS = 15
BRAND_LOGO_MAX_SOURCE_BYTES = 5 * 1024 * 1024
BRAND_LOGO_MAX_DIMENSION = 4096
BRAND_LOGO_MAX_PIXELS = 4096 * 4096
BRAND_LOGO_MAX_OUTPUT_BYTES = 72 * 1024 * 1024
_PLAN_IMAGE_CONTENT_TYPES = {"image/png", "image/jpeg", "image/webp", "image/gif"}
_BRAND_IMAGE_CONTENT_TYPES = {"image/png", "image/jpeg", "image/webp"}
_PLAN_IMAGE_FORMATS = {"PNG", "JPEG", "WEBP", "GIF"}
_BRAND_IMAGE_FORMATS = {"PNG", "JPEG", "WEBP"}


class InvalidPlanIcon(ValueError):
    pass


@dataclass(frozen=True)
class PlanIcon:
    data: bytes
    content_type: str = "image/png"


def _parse_https_url(url: str):
    if not url or len(url) > 2048 or any(ord(char) <= 32 or ord(char) > 126 for char in url):
        raise InvalidPlanIcon("Invalid icon URL")
    try:
        parsed = urlsplit(url)
        port = parsed.port
    except ValueError as exc:
        raise InvalidPlanIcon("Invalid icon URL") from exc
    if (
        parsed.scheme != "https" or not parsed.hostname or parsed.username is not None
        or parsed.password is not None or parsed.fragment or port == 0
        or "%" in parsed.hostname
    ):
        raise InvalidPlanIcon("Icon URL must use public HTTPS")
    return parsed


def validate_brand_logo_source_url(url: str) -> None:
    if not isinstance(url, str) or not url or len(url) > 2048:
        raise InvalidPlanIcon("Invalid icon URL")
    _parse_https_url(url)


def _resolve_public_ips(host: str, port: int) -> list[str]:
    addresses = socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    ips = list(dict.fromkeys(entry[4][0] for entry in addresses))
    if not ips or any(not ipaddress.ip_address(ip).is_global for ip in ips):
        raise InvalidPlanIcon("Icon URL resolves to a non-public address")
    return ips


class _PinnedHTTPSConnection(http.client.HTTPSConnection):
    def __init__(self, host: str, ips: list[str], port: int, timeout: float, deadline: float):
        super().__init__(host, port=port, timeout=timeout, context=ssl.create_default_context())
        self._ips = ips
        self._deadline = deadline

    def connect(self) -> None:
        error: OSError | None = None
        for ip in self._ips:
            remaining = self._deadline - time.monotonic()
            if remaining <= 0:
                raise InvalidPlanIcon("Icon download timed out")
            try:
                sock = socket.create_connection((ip, self.port), min(self.timeout, remaining))
            except OSError as exc:
                error = exc
                continue
            try:
                self.sock = self._context.wrap_socket(sock, server_hostname=self.host)
            except BaseException:
                sock.close()
                raise
            return
        raise error or OSError("Icon source is unavailable")


def _fetch_one(
    url: str,
    deadline: float,
    *,
    max_source_bytes: int = MAX_SOURCE_BYTES,
    accepted_content_types: set[str] = _PLAN_IMAGE_CONTENT_TYPES,
) -> tuple[int, str | None, bytes | None]:
    parsed = _parse_https_url(url)
    port = parsed.port or 443
    ips = _resolve_public_ips(parsed.hostname, port)
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise InvalidPlanIcon("Icon download timed out")
    connection = _PinnedHTTPSConnection(parsed.hostname, ips, port, min(5, remaining), deadline)
    try:
        target = parsed.path or "/"
        if parsed.query:
            target += "?" + parsed.query
        connection.request("GET", target, headers={
            "Accept": "image/*", "Accept-Encoding": "identity", "Host": parsed.netloc,
        })
        response = connection.getresponse()
        if response.status in (301, 302, 303, 307, 308):
            return response.status, response.getheader("Location"), None
        if response.status != 200:
            raise InvalidPlanIcon("Icon source is unavailable")
        if response.getheader("Content-Type", "").split(";", 1)[0].strip().lower() not in accepted_content_types:
            raise InvalidPlanIcon("Icon source is not a supported image")
        if response.getheader("Content-Encoding", "identity").lower() != "identity":
            raise InvalidPlanIcon("Compressed icon responses are unsupported")
        length = response.getheader("Content-Length")
        if length is not None and (not length.isdecimal() or int(length) > max_source_bytes):
            raise InvalidPlanIcon("Icon source is too large")
        chunks = []
        size = 0
        while True:
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise InvalidPlanIcon("Icon download timed out")
            if connection.sock is not None:
                connection.sock.settimeout(remaining)
            chunk = response.read(min(65536, max_source_bytes + 1 - size))
            if not chunk:
                break
            chunks.append(chunk)
            size += len(chunk)
            if size > max_source_bytes:
                raise InvalidPlanIcon("Icon source is too large")
        return response.status, None, b"".join(chunks)
    finally:
        connection.close()


def _normalize_image(
    source: bytes,
    *,
    allowed_formats: set[str] = _PLAN_IMAGE_FORMATS,
    max_pixels: int = MAX_PIXELS,
    max_dimensions: tuple[int, int] | None = None,
    max_output_bytes: int = MAX_OUTPUT_BYTES,
) -> PlanIcon:
    try:
        with Image.open(io.BytesIO(source)) as image:
            dimensions_exceeded = max_dimensions is not None and (
                image.width > max_dimensions[0] or image.height > max_dimensions[1]
            )
            if image.format not in allowed_formats or image.width * image.height > max_pixels or dimensions_exceeded:
                raise InvalidPlanIcon("Unsupported icon image")
            image.verify()
        with Image.open(io.BytesIO(source)) as image:
            image.load()
            image = ImageOps.exif_transpose(image)
            mode = "RGBA" if image.mode in {"RGBA", "LA"} or "transparency" in image.info else "RGB"
            output = io.BytesIO()
            image.convert(mode).save(output, format="PNG")
            data = output.getvalue()
    except InvalidPlanIcon:
        raise
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
        raise InvalidPlanIcon("Invalid icon image") from exc
    if len(data) > max_output_bytes:
        raise InvalidPlanIcon("Icon image is too large")
    return PlanIcon(data=data)


def _download_icon(url: str) -> PlanIcon:
    deadline = time.monotonic() + MAX_FETCH_SECONDS
    current = url
    for redirect_count in range(MAX_REDIRECTS + 1):
        status, location, data = _fetch_one(current, deadline)
        if status == 200:
            return _normalize_image(data or b"")
        if redirect_count == MAX_REDIRECTS or not location:
            raise InvalidPlanIcon("Icon source redirected too many times")
        current = urljoin(current, location)
        _parse_https_url(current)
    raise InvalidPlanIcon("Icon source redirected too many times")


async def download_plan_icon(url: str) -> PlanIcon:
    _parse_https_url(url)
    try:
        return await asyncio.wait_for(asyncio.to_thread(_download_icon, url), timeout=MAX_FETCH_SECONDS + 1)
    except (OSError, ssl.SSLError, http.client.HTTPException, TimeoutError) as exc:
        raise InvalidPlanIcon("Icon source is unavailable") from exc


def _download_brand_logo(url: str) -> PlanIcon:
    deadline = time.monotonic() + MAX_FETCH_SECONDS
    current = url
    for redirect_count in range(MAX_REDIRECTS + 1):
        status, location, data = _fetch_one(
            current,
            deadline,
            max_source_bytes=BRAND_LOGO_MAX_SOURCE_BYTES,
            accepted_content_types=_BRAND_IMAGE_CONTENT_TYPES,
        )
        if status == 200:
            return _normalize_image(
                data or b"",
                allowed_formats=_BRAND_IMAGE_FORMATS,
                max_pixels=BRAND_LOGO_MAX_PIXELS,
                max_dimensions=(BRAND_LOGO_MAX_DIMENSION, BRAND_LOGO_MAX_DIMENSION),
                max_output_bytes=BRAND_LOGO_MAX_OUTPUT_BYTES,
            )
        if redirect_count == MAX_REDIRECTS or not location:
            raise InvalidPlanIcon("Icon source redirected too many times")
        current = urljoin(current, location)
        _parse_https_url(current)
    raise InvalidPlanIcon("Icon source redirected too many times")


async def download_brand_logo(url: str) -> PlanIcon:
    validate_brand_logo_source_url(url)
    try:
        return await asyncio.wait_for(
            asyncio.to_thread(_download_brand_logo, url), timeout=MAX_FETCH_SECONDS + 1
        )
    except (OSError, ssl.SSLError, http.client.HTTPException, TimeoutError) as exc:
        raise InvalidPlanIcon("Icon source is unavailable") from exc


def normalize_brand_logo(source: bytes) -> PlanIcon:
    return _normalize_image(
        source,
        allowed_formats=_BRAND_IMAGE_FORMATS,
        max_pixels=BRAND_LOGO_MAX_PIXELS,
        max_dimensions=(BRAND_LOGO_MAX_DIMENSION, BRAND_LOGO_MAX_DIMENSION),
        max_output_bytes=BRAND_LOGO_MAX_OUTPUT_BYTES,
    )


def store_plan_icon(plan: Plan, source_url: str | None, icon: PlanIcon | None) -> None:
    previous = plan.icon_data
    plan.icon_source_url = source_url
    plan.icon_data = icon.data if icon else None
    plan.icon_content_type = icon.content_type if icon else None
    if icon is None:
        plan.icon_revision = None
    elif previous != icon.data:
        plan.icon_revision = max((plan.icon_revision or 0) + 1, int(time.time() * 1000))
