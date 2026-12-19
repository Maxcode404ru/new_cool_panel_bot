import logging

from starlette.middleware.base import BaseHTTPMiddleware
from starlette.requests import Request
from starlette.responses import PlainTextResponse

from app.services import error_codes

logger = logging.getLogger(__name__)

ERROR_NUMBER_HEADER = "X-Error-Number"


class ErrorNumberMiddleware(BaseHTTPMiddleware):
    async def dispatch(self, request: Request, call_next):
        try:
            response = await call_next(request)
        except Exception:
            logger.exception("Unhandled error while serving %s %s", request.method, request.url.path)
            response = PlainTextResponse(
                "Internal Server Error",
                status_code=500,
                headers={ERROR_NUMBER_HEADER: error_codes.number_for_status(500)},
            )
        if response.status_code >= 400 and ERROR_NUMBER_HEADER not in response.headers:
            response.headers[ERROR_NUMBER_HEADER] = error_codes.number_for_status(response.status_code)
        return response
