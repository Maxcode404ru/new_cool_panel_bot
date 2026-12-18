from app.config import settings


def provider_callback_url(provider: str) -> str:
    return f"{settings.get_oauth_redirect_base_url()}/api/auth/{provider}/callback"
