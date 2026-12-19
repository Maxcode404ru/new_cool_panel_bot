from fastapi import APIRouter, File, Form, HTTPException, Response, UploadFile, status
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.api.deps import DB, CabinetAuth
from app.api.v1.support import TicketOut, _status_for, _to_ticket_out, read_message_images
from app.models import SupportTicket, User
from app.models.support_ticket import TICKET_CATEGORIES
from app.services import tickets
from app.api.v1.me_common import _get_session_user

router = APIRouter(prefix="/me", tags=["cabinet"])


class CabinetTicketCreateRequest(BaseModel):
    category: str
    text: str


@router.get("/support/categories")
async def get_me_support_categories(session: dict = CabinetAuth):
    return list(TICKET_CATEGORIES)


@router.get("/support/tickets", response_model=list[TicketOut])
async def list_me_tickets(session: dict = CabinetAuth, db: AsyncSession = DB):
    user = await _get_session_user(db, session)
    result = await db.execute(
        select(SupportTicket)
        .options(selectinload(SupportTicket.messages))
        .where(SupportTicket.user_id == user.id)
        .order_by(SupportTicket.updated_at.desc())
    )
    return [_to_ticket_out(t) for t in result.scalars().all()]


async def _get_own_me_ticket(db: AsyncSession, user: User, ticket_id: int) -> SupportTicket:
    ticket = await tickets.get_ticket(db, ticket_id)
    if not ticket or ticket.user_id != user.id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found")
    return ticket


@router.post("/support/tickets", response_model=TicketOut)
async def create_me_ticket(
    body: CabinetTicketCreateRequest, session: dict = CabinetAuth, db: AsyncSession = DB
):
    user = await _get_session_user(db, session)
    try:
        ticket = await tickets.create_ticket(db, user, body.category, body.text)
    except tickets.TicketError as exc:
        raise HTTPException(status_code=_status_for(exc.code), detail=exc.code)
    ticket = await tickets.get_ticket(db, ticket.id)
    return _to_ticket_out(ticket)


@router.get("/support/tickets/{ticket_id}", response_model=TicketOut)
async def get_me_ticket(ticket_id: int, session: dict = CabinetAuth, db: AsyncSession = DB):
    user = await _get_session_user(db, session)
    ticket = await _get_own_me_ticket(db, user, ticket_id)
    return _to_ticket_out(ticket)


@router.post("/support/tickets/{ticket_id}/messages", response_model=TicketOut)
async def add_me_ticket_message(
    ticket_id: int,
    text: str | None = Form(None),
    image: UploadFile | None = File(None),
    images: list[UploadFile] | None = File(None),
    session: dict = CabinetAuth,
    db: AsyncSession = DB,
):
    user = await _get_session_user(db, session)
    ticket = await _get_own_me_ticket(db, user, ticket_id)
    images_raw = await read_message_images(image, images)
    try:
        await tickets.add_message(db, ticket, sender_type="user", text=text, images_raw=images_raw)
    except tickets.TicketError as exc:
        raise HTTPException(status_code=_status_for(exc.code), detail=exc.code)
    ticket = await tickets.get_ticket(db, ticket_id)
    return _to_ticket_out(ticket)


@router.post("/support/tickets/{ticket_id}/close", response_model=TicketOut)
async def close_me_ticket(ticket_id: int, session: dict = CabinetAuth, db: AsyncSession = DB):
    user = await _get_session_user(db, session)
    ticket = await _get_own_me_ticket(db, user, ticket_id)
    try:
        await tickets.close_ticket(db, ticket, closed_by="user")
    except tickets.TicketError as exc:
        raise HTTPException(status_code=_status_for(exc.code), detail=exc.code)
    ticket = await tickets.get_ticket(db, ticket_id)
    return _to_ticket_out(ticket)


@router.get("/support/tickets/{ticket_id}/messages/{message_id}/image")
async def get_me_ticket_message_image(
    ticket_id: int, message_id: int, session: dict = CabinetAuth, db: AsyncSession = DB
):
    user = await _get_session_user(db, session)
    ticket = await _get_own_me_ticket(db, user, ticket_id)
    image = await tickets.get_message_image(db, ticket.id, message_id)
    if image is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image not found")
    content, media_type = image
    return Response(content=content, media_type=media_type)


@router.get("/support/tickets/{ticket_id}/messages/{message_id}/images/{image_id}")
async def get_me_ticket_message_image_by_id(
    ticket_id: int, message_id: int, image_id: int, session: dict = CabinetAuth, db: AsyncSession = DB
):
    user = await _get_session_user(db, session)
    ticket = await _get_own_me_ticket(db, user, ticket_id)
    image = await tickets.get_message_image(db, ticket.id, message_id, image_id)
    if image is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image not found")
    content, media_type = image
    return Response(content=content, media_type=media_type)
