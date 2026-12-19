"""Shared rendering of backend-provided information documents."""

import html
from urllib.parse import urlencode, urlsplit

LEGAL_DOCUMENTS = (
    ("terms", "terms_document_name", "agreement"),
    ("privacy", "privacy_document_name", "privacy"),
)


def backend_document_url(document: dict) -> str | None:
    """Return only an absolute HTTP(S) URL supplied by the backend."""
    raw_url = document.get("url")
    if not isinstance(raw_url, str):
        return None
    url = raw_url.strip()
    try:
        parsed = urlsplit(url)
    except ValueError:
        return None
    if parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    if parsed.username or parsed.password:
        return None
    return url


def legal_document_url(public_origin: str, slug: str) -> str:
    """Build the same cabinet URL the backend uses for a document slug."""
    return f"{public_origin}/information?{urlencode({'tab': 'documents', 'document': slug})}"


def format_document_item(translations: dict, url: str, name: str) -> str:
    return translations["document_item"].format(
        url=html.escape(url, quote=True),
        name=html.escape(name),
    )
