from datetime import datetime, timezone

from fastapi import HTTPException

from app.api.v1.information import get_document, get_faq, get_news_item, list_documents
from app.config import settings
from app.models import Broadcast, Document, Faq


async def test_faq_localization(db):
    db.add(Faq(question_ru="Вопрос?", question_en="Question?", answer_ru="Ответ", answer_en="Answer", is_active=True))
    db.add(Faq(question_ru="Скрыт", question_en="Hidden", answer_ru="x", answer_en="x", is_active=False))
    await db.commit()

    ru = await get_faq(lang="ru", db=db)
    en = await get_faq(lang="en", db=db)

    assert len(ru) == 1
    assert ru[0].question == "Вопрос?"
    assert en[0].question == "Question?"


async def test_documents_are_publicly_readable_without_auth(db, monkeypatch):
    monkeypatch.setattr(settings, "allowed_origins", "https://public.example.test/")
    db.add(Document(slug="terms", name_ru="Соглашение", name_en="User Agreement", body_en="Hello", is_default=True))
    await db.commit()

    items = await list_documents(lang="ru", db=db)
    assert {i.slug for i in items} == {"terms"}
    assert items[0].name == "Соглашение"
    assert items[0].url == "https://public.example.test/information?tab=documents&document=terms"

    items_en = await list_documents(lang="en", db=db)
    assert items_en[0].name == "User Agreement"
    assert items_en[0].url == items[0].url

    terms = await get_document(slug="terms", lang="en", db=db)
    assert terms.slug == "terms"
    assert terms.name == "User Agreement"
    assert terms.body == "Hello"


async def test_single_news_item_is_publicly_readable_by_id(db):
    sent = Broadcast(
        body_markdown="Hello", target_category="all", status="sent",
        sent_at=datetime.now(timezone.utc),
    )
    draft = Broadcast(body_markdown="Not out yet", target_category="all", status="draft")
    db.add_all([sent, draft])
    await db.commit()
    await db.refresh(sent)
    await db.refresh(draft)

    item = await get_news_item(sent.id, db=db)
    assert item.id == sent.id
    assert item.body_markdown == "Hello"

    try:
        await get_news_item(draft.id, db=db)
        assert False, "expected HTTPException"
    except HTTPException as exc:
        assert exc.status_code == 404

    try:
        await get_news_item(999999, db=db)
        assert False, "expected HTTPException"
    except HTTPException as exc:
        assert exc.status_code == 404


async def test_default_documents_cannot_be_deleted(db):
    from app.api.v1.admin_documents import delete_admin_document

    document = Document(slug="terms", name_ru="Соглашение", name_en="User Agreement", is_default=True)
    db.add(document)
    await db.commit()
    await db.refresh(document)

    try:
        await delete_admin_document(document.id, db=db)
        assert False, "expected HTTPException"
    except HTTPException as exc:
        assert exc.status_code == 409
