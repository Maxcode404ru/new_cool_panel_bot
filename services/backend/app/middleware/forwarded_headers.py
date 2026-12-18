from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

from app.config import settings
from app.services.client_address import SOCKET_PEER_SCOPE_KEY


class ForwardedHeadersMiddleware:
    def __init__(self, app, trusted_hosts: str | None = None) -> None:
        self.app = app
        self.proxy_headers = ProxyHeadersMiddleware(
            app,
            trusted_hosts=trusted_hosts if trusted_hosts is not None else settings.trusted_proxy_networks,
        )

    async def __call__(self, scope, receive, send) -> None:
        if scope["type"] in ("http", "websocket"):
            client = scope.get("client")
            if client:
                scope[SOCKET_PEER_SCOPE_KEY] = client[0]
        await self.proxy_headers(scope, receive, send)
