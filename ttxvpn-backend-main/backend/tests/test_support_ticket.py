from io import BytesIO

import pytest
from PIL import Image
from sqlalchemy import inspect

from app.config import settings
from app.services.tickets import TicketError, add_message, close_ticket, create_ticket, get_ticket


def _png(size: tuple[int, int] = (4, 4)) -> bytes:
    out = BytesIO()
    Image.new("RGB", size, (10, 20, 30)).save(out, format="PNG")
    return out.getvalue()


async def test_admin_ticket_output_contains_closed_at_and_safe_remnawave_url(db, make_user, monkeypatch):
    from app.api.v1.admin_support import list_admin_tickets

    monkeypatch.setattr(settings, "remnawave_url", "https://rw.example.test/")
    user = await make_user(telegram_id=801007, remnawave_numeric_id=42)
    ticket = await create_ticket(db, user, "other", "hello")
    result = await list_admin_tickets(ticket_status=None, category=None, page=1, page_size=20, db=db)
    assert result.items[0].closed_at is None
    assert result.items[0].remnawave_url == "https://rw.example.test/users/42"

    ticket = await get_ticket(db, ticket.id)
    await close_ticket(db, ticket, "admin")
    result = await list_admin_tickets(ticket_status=None, category=None, page=1, page_size=20, db=db)
    assert result.items[0].closed_at is not None


async def test_ticket_views_do_not_load_image_bytes(db, make_user):
    from app.api.v1.me_support import (
        get_me_ticket_message_image,
        get_me_ticket_message_image_by_id,
        list_me_tickets,
    )

    user = await make_user(telegram_id=801008)
    ticket = await create_ticket(db, user, "technical", "screenshot")
    message = await add_message(
        db, await get_ticket(db, ticket.id), "user", images_raw=[_png((4, 4)), _png((6, 2))],
    )
    db.expunge_all()

    listed = await list_me_tickets(session={"user_id": user.id}, db=db)
    assert [m.has_image for m in listed[0].messages] == [False, True]
    assert listed[0].messages[1].image_ids == message.image_ids
    detail = await get_ticket(db, ticket.id)
    images = [image for m in detail.messages for image in m.images]
    assert [image.position for image in images] == [0, 1]
    assert all("data" in inspect(image).unloaded for image in images)

    session = {"user_id": user.id}
    first = await get_me_ticket_message_image(ticket.id, message.id, session=session, db=db)
    second = await get_me_ticket_message_image_by_id(
        ticket.id, message.id, message.image_ids[1], session=session, db=db,
    )
    assert first.media_type == "image/jpeg"
    assert Image.open(BytesIO(first.body)).size == (4, 4)
    assert Image.open(BytesIO(second.body)).size == (6, 2)


async def test_message_accepts_at_most_ten_images(db, make_user):
    user = await make_user(telegram_id=801009)
    ticket_id = (await create_ticket(db, user, "technical", "screenshots")).id

    with pytest.raises(TicketError) as exc:
        await add_message(db, await get_ticket(db, ticket_id), "user", images_raw=[_png()] * 11)
    assert exc.value.code == "too_many_images"

    await add_message(db, await get_ticket(db, ticket_id), "user", images_raw=[_png()] * 10)
    await add_message(db, await get_ticket(db, ticket_id), "user", images_raw=[_png()] * 10)
    second_ticket = await create_ticket(db, user, "billing", "more")
    await add_message(db, await get_ticket(db, second_ticket.id), "user", images_raw=[_png()])
    await add_message(db, await get_ticket(db, ticket_id), "admin", images_raw=[_png()] * 10)

    detail = await get_ticket(db, ticket_id)
    assert [len(m.images) for m in detail.messages] == [0, 10, 10, 10]


async def test_upload_route_rejects_more_than_ten_files_before_reading():
    from fastapi import HTTPException
    from starlette.datastructures import UploadFile

    from app.api.v1.support import read_message_images

    uploads = [UploadFile(BytesIO(_png())) for _ in range(10)]
    assert len(await read_message_images(UploadFile(BytesIO(b"x")), uploads[:9])) == 10
    with pytest.raises(HTTPException) as exc:
        await read_message_images(UploadFile(BytesIO(b"x")), uploads)
    assert (exc.value.status_code, exc.value.detail) == (400, "too_many_images")
