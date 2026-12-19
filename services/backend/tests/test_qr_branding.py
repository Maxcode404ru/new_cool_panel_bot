import base64
import io

import pytest
import segno
from PIL import Image, ImageChops, ImageDraw

from app.config import settings
from app.models import ProjectBranding
from app.services import branding, qr


@pytest.fixture(autouse=True)
def _reset_qr_branding():
    branding.set_qr_brand_assets(None, "TWENTUR VPN", "light")
    yield
    branding.set_qr_brand_assets(None, "TWENTUR VPN", "light")


def _png_bytes(color):
    buffer = io.BytesIO()
    Image.new("RGBA", (128, 128), color).save(buffer, format="PNG")
    return buffer.getvalue()


def _zone_bounds(data: str) -> tuple[int, int, int, int]:
    size = len(segno.make_qr(data, error="h").matrix)
    modules = size + qr._QUIET_ZONE * 2
    scale = max(qr._IMAGE_SIZE // modules, 8)
    zone_modules = qr._logo_zone_modules(size)
    return qr._logo_zone_bounds(size, scale, qr._QUIET_ZONE, zone_modules)


def _is_grayscale(image: Image.Image) -> bool:
    red, green, blue = image.convert("RGB").split()
    return (
        ImageChops.difference(red, green).getbbox() is None
        and ImageChops.difference(green, blue).getbbox() is None
    )


def test_branded_qr_is_a_square_png_with_a_logo_area():
    branding.set_qr_brand_assets(None, "TWENTUR VPN")
    image = Image.open(io.BytesIO(qr.generate_qr_png("https://example.test/sub")))
    assert image.format == "PNG"
    assert image.width == image.height
    assert image.width >= 512
    assert image.mode == "RGB"


def test_data_modules_are_rendered_outside_finders_and_logo_zone():
    branding.set_qr_brand_assets(None, "TWENTUR VPN")
    data = "https://example.test/sub"
    image = Image.open(io.BytesIO(qr.generate_qr_png(data)))
    code = qr._make_qr(data)
    size = len(code.matrix)
    modules = size + qr._QUIET_ZONE * 2
    scale = max(qr._IMAGE_SIZE // modules, 8)
    positions = qr._finder_positions(size)
    zone_modules = qr._logo_zone_modules(size)
    zone_start = (size - zone_modules) // 2
    zone_end = zone_start + zone_modules
    samples = 0
    for y in range(size):
        for x in range(size):
            if not code.matrix[y][x] or qr._in_finder(x, y, positions):
                continue
            if zone_start <= x < zone_end and zone_start <= y < zone_end:
                continue
            px = int((x + qr._QUIET_ZONE + 0.5) * scale)
            py = int((y + qr._QUIET_ZONE + 0.5) * scale)
            if image.getpixel((px, py))[0] < 128:
                samples += 1
                if samples >= 5:
                    return
    raise AssertionError("data modules were not rendered")


def _loop_areas(dark: set[tuple[int, int]]) -> list[float]:
    loops = [qr._simplify_loop(loop) for loop in qr._trace_loops(dark)]
    return sorted(qr._signed_area(loop) for loop in loops if len(loop) >= 4)


def test_trace_loops_merges_adjacent_modules():
    assert _loop_areas({(0, 0), (1, 0)}) == [2.0]
    assert _loop_areas({(0, 0), (1, 0), (0, 1)}) == [3.0]


def test_trace_loops_keeps_diagonal_modules_separate():
    assert _loop_areas({(0, 0), (1, 1)}) == [1.0, 1.0]


def test_trace_loops_handles_hole_and_island():
    ring = {
        (x, y)
        for x in range(5)
        for y in range(5)
        if x in (0, 4) or y in (0, 4)
    }
    ring.add((2, 2))
    assert _loop_areas(ring) == [-9.0, 1.0, 25.0]


def test_rounded_loop_keeps_one_module_line_within_bounds():
    points = qr._rounded_loop([(0, 0), (1, 0), (1, 3), (0, 3)], 0.30)
    assert min(point[0] for point in points) >= 0
    assert max(point[0] for point in points) <= 1
    assert min(point[1] for point in points) >= 0
    assert max(point[1] for point in points) <= 3


def test_adjacent_modules_do_not_leave_a_seam():
    size = 21
    matrix = [[0] * size for _ in range(size)]
    matrix[5][5] = 1
    matrix[5][6] = 1
    modules = size + qr._QUIET_ZONE * 2
    scale = max(qr._IMAGE_SIZE // modules, 8)
    image = Image.new("RGB", (modules * scale, modules * scale), (255, 255, 255))
    qr._draw_modules(
        image,
        matrix,
        scale,
        qr._QUIET_ZONE,
        (0, 0, 0),
        qr._logo_zone_modules(size),
    )
    x = int((6 + qr._QUIET_ZONE) * scale)
    y = int((5 + qr._QUIET_ZONE) * scale + 2)
    assert image.getpixel((x, y))[0] < 128


def test_light_theme_is_black_on_white():
    branding.set_qr_brand_assets(None, "TWENTUR VPN")
    image = Image.open(io.BytesIO(qr.generate_qr_png("https://example.test/sub")))
    assert image.getpixel((0, 0)) == (255, 255, 255)
    assert _is_grayscale(image)
    assert image.convert("L").getextrema()[0] == 0


def test_dark_theme_is_white_on_black():
    branding.set_qr_brand_assets(None, "TWENTUR VPN")
    image = Image.open(io.BytesIO(qr.generate_qr_png("https://example.test/sub", theme="dark")))
    assert image.getpixel((0, 0)) == (0, 0, 0)
    assert _is_grayscale(image)
    assert image.convert("L").getextrema()[1] == 255


def test_logo_zone_is_reserved_background():
    branding.set_qr_brand_assets(None, "TWENTUR VPN")
    data = "https://example.test/sub"
    image = Image.open(io.BytesIO(qr.generate_qr_png(data)))
    left, top, right, bottom = _zone_bounds(data)
    for point in (
        (left + 2, top + 2),
        (right - 3, top + 2),
        (left + 2, bottom - 3),
        (right - 3, bottom - 3),
    ):
        assert image.getpixel(point) == (255, 255, 255)


def test_modules_are_not_drawn_inside_logo_zone():
    data = "https://example.test/sub"
    code = segno.make_qr(data, error="h")
    size = len(code.matrix)
    modules = size + qr._QUIET_ZONE * 2
    scale = max(qr._IMAGE_SIZE // modules, 8)
    zone_modules = qr._logo_zone_modules(size)
    left, top, right, bottom = qr._logo_zone_bounds(size, scale, qr._QUIET_ZONE, zone_modules)
    image = Image.new("RGB", (modules * scale, modules * scale), (255, 255, 255))
    qr._draw_modules(
        image,
        code.matrix,
        scale,
        qr._QUIET_ZONE,
        (0, 0, 0),
        zone_modules,
    )
    inset = max(2, int(scale * 0.04) + 1)
    extrema = image.crop(
        (left + inset, top + inset, right - inset, bottom - inset)
    ).getextrema()
    assert all(low >= 250 for low, _high in extrema)


def test_logo_zone_does_not_touch_finder_patterns():
    for size in (21, 25, 29, 33, 37, 41, 45, 49, 57):
        zone_start = (size - qr._logo_zone_modules(size)) // 2
        zone_end = zone_start + qr._logo_zone_modules(size) - 1
        for finder_x, finder_y in qr._finder_positions(size):
            finder_end_x = finder_x + 6
            finder_end_y = finder_y + 6
            overlaps = (
                zone_start <= finder_end_x
                and finder_x <= zone_end
                and zone_start <= finder_end_y
                and finder_y <= zone_end
            )
            assert not overlaps


def test_logo_zone_does_not_touch_timing_patterns():
    for size in (21, 25, 29, 33, 37, 41, 45, 49, 57):
        zone_start = (size - qr._logo_zone_modules(size)) // 2
        assert zone_start > 6


def test_logo_zone_avoids_format_information_for_supported_versions():
    for size in (25, 29, 33, 37, 41, 45, 49, 57):
        zone_start = (size - qr._logo_zone_modules(size)) // 2
        assert zone_start > 8


def test_short_payload_uses_at_least_version_two():
    assert qr._make_qr("x").version >= 2


def test_configured_logo_changes_the_rendered_png():
    branding.set_qr_brand_assets(None, "TWENTUR VPN")
    without_logo = qr.generate_qr_png("https://example.test/sub")
    branding.set_qr_brand_assets(_png_bytes((0, 70, 200, 255)), "TWENTUR VPN")
    with_logo = qr.generate_qr_png("https://example.test/sub")
    assert without_logo != with_logo


def test_logo_mask_uses_alpha_channel():
    image = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    ImageDraw.Draw(image).rectangle((16, 16, 47, 47), fill=(255, 255, 255, 255))
    mask = qr._logo_mask(image)
    assert mask is not None
    assert mask.size == (32, 32)
    assert mask.getpixel((0, 0)) == 255


def test_logo_mask_uses_luminance_for_opaque_logo():
    image = Image.new("RGB", (64, 64), (255, 255, 255))
    ImageDraw.Draw(image).rectangle((16, 16, 47, 47), fill=(0, 0, 0))
    mask = qr._logo_mask(image)
    assert mask is not None
    assert mask.size == (32, 32)
    assert mask.getpixel((0, 0)) == 255


def test_qr_requires_data():
    try:
        qr.generate_qr_png("")
    except ValueError as exc:
        assert str(exc) == "qr_data_required"
    else:
        raise AssertionError("empty QR data must be rejected")


def test_qr_rejects_unknown_theme():
    try:
        qr.generate_qr_png("https://example.test/sub", theme="sepia")
    except ValueError as exc:
        assert str(exc) == "invalid_qr_theme"
    else:
        raise AssertionError("unknown QR theme must be rejected")


def test_base64_payment_qr_defaults_to_light():
    branding.set_qr_brand_assets(None, "TWENTUR VPN")
    raw = base64.b64decode(qr.generate_qr_png_b64("https://example.test/pay"))
    image = Image.open(io.BytesIO(raw))
    assert image.format == "PNG"
    assert image.getpixel((0, 0)) == (255, 255, 255)


async def test_refresh_qr_brand_assets_caches_project_theme(db):
    db.add(ProjectBranding(id=1, name="TWENTUR VPN", theme="dark"))
    await db.commit()
    await branding.refresh_qr_brand_assets(db)
    assert branding.get_qr_theme() == "dark"


async def test_public_qr_route_returns_a_branded_png(client):
    response = await client.get("/api/branding/qr", params={"data": "https://example.test/sub"})
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.headers["x-content-type-options"] == "nosniff"
    image = Image.open(io.BytesIO(response.content))
    assert image.format == "PNG"
    assert image.getpixel((0, 0)) == (255, 255, 255)


async def test_public_qr_route_supports_dark_theme(client):
    response = await client.get(
        "/api/branding/qr",
        params={"data": "https://example.test/sub", "theme": "dark"},
    )
    assert response.status_code == 200
    image = Image.open(io.BytesIO(response.content))
    assert image.getpixel((0, 0)) == (0, 0, 0)


async def test_public_qr_route_uses_configured_dark_theme(client):
    branding.set_qr_brand_assets(None, "TWENTUR VPN", "dark")
    response = await client.get(
        "/api/branding/qr",
        params={"data": "https://example.test/sub"},
    )
    assert response.status_code == 200
    image = Image.open(io.BytesIO(response.content))
    assert image.getpixel((0, 0)) == (0, 0, 0)


async def test_public_qr_route_uses_light_for_internal_requests(client, monkeypatch):
    monkeypatch.setattr(settings, "internal_api_key", "test-internal-key")
    branding.set_qr_brand_assets(None, "TWENTUR VPN", "dark")
    response = await client.get(
        "/api/branding/qr",
        params={"data": "https://example.test/sub"},
        headers={"X-Internal-Key": "test-internal-key"},
    )
    assert response.status_code == 200
    image = Image.open(io.BytesIO(response.content))
    assert image.getpixel((0, 0)) == (255, 255, 255)


async def test_public_qr_route_ignores_invalid_internal_key(client, monkeypatch):
    monkeypatch.setattr(settings, "internal_api_key", "test-internal-key")
    branding.set_qr_brand_assets(None, "TWENTUR VPN", "dark")
    response = await client.get(
        "/api/branding/qr",
        params={"data": "https://example.test/sub"},
        headers={"X-Internal-Key": "wrong-key"},
    )
    assert response.status_code == 200
    image = Image.open(io.BytesIO(response.content))
    assert image.getpixel((0, 0)) == (0, 0, 0)


def test_internal_request_rejects_non_ascii_key(monkeypatch):
    from app.api.v1 import branding as branding_api

    monkeypatch.setattr(settings, "internal_api_key", "test-internal-key")
    assert branding_api._is_internal_request("ключ") is False


async def test_public_qr_route_explicit_theme_overrides_configured_theme(client):
    branding.set_qr_brand_assets(None, "TWENTUR VPN", "dark")
    response = await client.get(
        "/api/branding/qr",
        params={"data": "https://example.test/sub", "theme": "light"},
    )
    assert response.status_code == 200
    image = Image.open(io.BytesIO(response.content))
    assert image.getpixel((0, 0)) == (255, 255, 255)


async def test_public_qr_route_auto_theme_falls_back_to_light(client):
    branding.set_qr_brand_assets(None, "TWENTUR VPN", "auto")
    response = await client.get(
        "/api/branding/qr",
        params={"data": "https://example.test/sub"},
    )
    assert response.status_code == 200
    image = Image.open(io.BytesIO(response.content))
    assert image.getpixel((0, 0)) == (255, 255, 255)


async def test_public_qr_route_auto_parameter_uses_configured_theme(client):
    branding.set_qr_brand_assets(None, "TWENTUR VPN", "dark")
    response = await client.get(
        "/api/branding/qr",
        params={"data": "https://example.test/sub", "theme": "auto"},
    )
    assert response.status_code == 200
    image = Image.open(io.BytesIO(response.content))
    assert image.getpixel((0, 0)) == (0, 0, 0)


async def test_public_qr_route_rejects_unknown_theme(client):
    response = await client.get(
        "/api/branding/qr",
        params={"data": "https://example.test/sub", "theme": "sepia"},
    )
    assert response.status_code == 422


async def test_public_qr_route_rejects_oversized_data(client):
    response = await client.get("/api/branding/qr", params={"data": "x" * 2049})
    assert response.status_code == 422
    assert response.headers["x-error-number"] == "E9007"
