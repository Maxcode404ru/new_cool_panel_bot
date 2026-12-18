import pytest
from fastapi import HTTPException

from app.api.v1.admin_information import (
    AdminInformationVisibilityUpdate,
    update_admin_information_visibility,
)
from app.api.v1.information import (
    get_faq,
    get_news,
    get_public_information_visibility,
    get_document,
)
from app.models import AdminInformationVisibility, Document, Faq
from app.services.information_visibility import get_information_visibility


async def test_information_visibility_is_shared_by_public_and_admin_endpoints(db, make_user):
    user = await make_user(telegram_id=801005)
    output = await update_admin_information_visibility(
        AdminInformationVisibilityUpdate(news=False, faq=True, documents=False),
        db=db,
        session={"user_id": user.id},
    )
    assert output.news is False
    public = await get_public_information_visibility(db)
    assert public.news is False
    assert public.documents is False
    snapshot = await get_information_visibility(db)
    assert snapshot.faq is True


async def test_disabled_information_sections_return_404_but_legal_documents_remain_readable(db):
    db.add(AdminInformationVisibility(id=1, news=False, faq=False, documents=False))
    db.add(Faq(
        question_ru="Вопрос",
        question_en="Question",
        answer_ru="Ответ",
        answer_en="Answer",
    ))
    db.add_all([
        Document(slug="terms", name_ru="Условия", name_en="Terms", body_ru="terms"),
        Document(slug="about", name_ru="О проекте", name_en="About", body_ru="about"),
    ])
    await db.commit()

    for call in (lambda: get_news(db=db), lambda: get_faq(db=db)):
        with pytest.raises(HTTPException) as blocked:
            await call()
        assert blocked.value.status_code == 404
        assert blocked.value.detail == "information_section_disabled"

    with pytest.raises(HTTPException) as custom_document:
        await get_document(slug="about", db=db)
    assert custom_document.value.detail == "information_section_disabled"
    assert (await get_document(slug="terms", db=db)).slug == "terms"


async def test_legal_documents_stay_readable_with_disabled_visibility_and_empty_bodies(db):
    db.add(AdminInformationVisibility(id=1, news=False, faq=False, documents=False))
    db.add_all([
        Document(slug="terms", name_ru="Пользовательское соглашение", name_en="User Agreement"),
        Document(slug="privacy", name_ru="Политика конфиденциальности", name_en="Privacy Policy"),
        Document(slug="about", name_ru="О проекте", name_en="About", body_ru="about"),
    ])
    await db.commit()

    for slug in ("terms", "privacy"):
        document = await get_document(slug=slug, db=db)
        assert document.slug == slug
        assert document.body == ""

    with pytest.raises(HTTPException) as custom_document:
        await get_document(slug="about", db=db)
    assert custom_document.value.status_code == 404
    assert custom_document.value.detail == "information_section_disabled"
