import io

from PIL import Image

from app.services import branding, qr


def _png_bytes(color):
    buffer = io.BytesIO()
    Image.new("RGBA", (128, 128), color).save(buffer, format="PNG")
    return buffer.getvalue()


def test_branded_qr_is_a_square_png_with_a_logo_area():
    branding.set_qr_brand_assets(None, "TWENTUR VPN")
    image = Image.open(io.BytesIO(qr.generate_qr_png("https://example.test/sub")))
    assert image.format == "PNG"
    assert image.width == image.height
    assert image.width >= 512
    assert image.mode == "RGB"


def test_configured_logo_changes_the_rendered_png():
    branding.set_qr_brand_assets(None, "TWENTUR VPN")
    without_logo = qr.generate_qr_png("https://example.test/sub")
    branding.set_qr_brand_assets(_png_bytes((0, 70, 200, 255)), "TWENTUR VPN")
    with_logo = qr.generate_qr_png("https://example.test/sub")
    assert without_logo != with_logo


def test_qr_requires_data():
    try:
        qr.generate_qr_png("")
    except ValueError as exc:
        assert str(exc) == "qr_data_required"
    else:
        raise AssertionError("empty QR data must be rejected")


async def test_public_qr_route_returns_a_branded_png(client):
    response = await client.get("/api/branding/qr", params={"data": "https://example.test/sub"})
    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert Image.open(io.BytesIO(response.content)).format == "PNG"


async def test_public_qr_route_rejects_oversized_data(client):
    response = await client.get("/api/branding/qr", params={"data": "x" * 2049})
    assert response.status_code == 422
    assert response.headers["x-error-number"] == "E9007"
