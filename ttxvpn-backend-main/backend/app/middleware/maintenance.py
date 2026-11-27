from fastapi import Request
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from app.database import AsyncSessionFactory
from app.middleware.error_numbers import ERROR_NUMBER_HEADER
from app.services import error_codes
from app.services.maintenance import is_maintenance_active


def _is_protected_mutation(request: Request) -> bool:
    if request.method not in {"POST", "PATCH", "DELETE"}:
        return False
    path = request.url.path
    if not path.startswith("/api/"):
        return False
    if path.startswith((
        "/api/admin",
        "/api/auth",
        "/api/health",
        "/api/maintenance",
        "/api/information",
        "/api/system",
    )):
        return False
    return path.startswith((
        "/api/me",
        "/api/payments",
        "/api/promo",
        "/api/referral",
        "/api/users",
    ))


class MaintenanceMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        if _is_protected_mutation(request):
            try:
                async with AsyncSessionFactory() as db:
                    if await is_maintenance_active(db):
                        return JSONResponse(
                            status_code=503,
                            content={"detail": "maintenance_active"},
                            headers={
                                ERROR_NUMBER_HEADER: error_codes.number_for("maintenance_active") or "E5005"
                            },
                        )
            except Exception:
                pass
        return await call_next(request)
