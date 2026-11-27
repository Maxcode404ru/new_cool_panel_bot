from datetime import datetime

from fastapi import HTTPException, UploadFile, status
from pydantic import BaseModel

from app.config import settings
from app.models import SupportTicket
from app.services.tickets import MAX_IMAGES_PER_MESSAGE

_TICKET_ERROR_STATUS = {
    "invalid_category": status.HTTP_400_BAD_REQUEST,
    "empty_message": status.HTTP_400_BAD_REQUEST,
    "message_too_long": status.HTTP_400_BAD_REQUEST,
    "too_many_open_tickets": status.HTTP_429_TOO_MANY_REQUESTS,
    "ticket_closed": status.HTTP_409_CONFLICT,
    "too_many_images": status.HTTP_400_BAD_REQUEST,
}


def _status_for(code: str) -> int:
    base = code.split(":", 1)[0]
    return _TICKET_ERROR_STATUS.get(base, status.HTTP_400_BAD_REQUEST)


async def read_message_images(image: UploadFile | None, images: list[UploadFile] | None) -> list[bytes]:
    uploads = [upload for upload in [image, *(images or [])] if upload is not None]
    if len(uploads) > MAX_IMAGES_PER_MESSAGE:
        raise HTTPException(status_code=_status_for("too_many_images"), detail="too_many_images")
    limit = settings.ticket_image_max_mb * 1024 * 1024 + 1
    return [await upload.read(limit) for upload in uploads]


class TicketMessageOut(BaseModel):
    id: int
    sender_type: str
    text: str | None
    has_image: bool
    image_ids: list[int]
    created_at: datetime


class TicketOut(BaseModel):
    id: int
    category: str
    status: str
    created_at: datetime
    updated_at: datetime
    messages: list[TicketMessageOut]


def _to_ticket_out(ticket: SupportTicket) -> TicketOut:
    return TicketOut(
        id=ticket.id,
        category=ticket.category,
        status=ticket.status,
        created_at=ticket.created_at,
        updated_at=ticket.updated_at,
        messages=[
            TicketMessageOut(
                id=m.id, sender_type=m.sender_type, text=m.text,
                has_image=m.has_image, image_ids=m.image_ids, created_at=m.created_at,
            )
            for m in ticket.messages
        ],
    )
