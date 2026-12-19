import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api.v1.admin_payment_providers import (
    AdminPaymentProviderUpdate, update_admin_payment_provider,
)
from app.config import settings
from app.models import ApplicationSecret, Payment, PaymentProviderSettings
from app.services import moxin, payment_checker
from app.services.secret_encryption import SecretCategory, decrypt_secret
from app.services.secret_store import set_secret
from tests.test_moxin import CREDS, LINK_ID, _configured, _link, _method, _payment, _sign

CASH_KEY = 'dg_live_cash_test'
CASH = moxin.MoxinCredentials(7, '', '', CREDS.webhook_secret, cash_key=CASH_KEY, payment_timeout_minutes=45)
EXPIRES = '2026-09-17T18:50:00+03:00'


@pytest.fixture(autouse=True)
def _isolate(monkeypatch, db):
    async def _quiet(*args, **kwargs):
        return False

    monkeypatch.setattr('app.middleware.maintenance.is_maintenance_active', _quiet)
    monkeypatch.setattr('app.services.notify._send', _quiet)
    monkeypatch.setattr(settings, 'payment_recreate_cooldown_seconds', 0)
    monkeypatch.setattr(payment_checker, 'AsyncSessionFactory', async_sessionmaker(db.bind, expire_on_commit=False))


async def _cash_configured(db, timeout=None):
    db.add(PaymentProviderSettings(provider='moxin', webhook_path='/api/moxin', shop_id=7,
        payment_timeout_minutes=timeout))
    await set_secret(db, 'moxin_cash_key', SecretCategory.PAYMENTS, CASH_KEY)
    await set_secret(db, 'moxin_webhook_secret', SecretCategory.PAYMENTS, CREDS.webhook_secret)
    await db.commit()


def _transport(monkeypatch, status=201, **overrides):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(status, json=_link(expires_at=EXPIRES, **overrides))

    real_client = httpx.AsyncClient
    monkeypatch.setattr(moxin.httpx, 'AsyncClient',
        lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))
    return calls


# ─── Provider API ────────────────────────────────────────────────────────────

def test_auth_mode_prefers_account_keys_and_requires_shop_and_webhook_secret():
    assert CASH.auth_mode == 'cash' and CASH.configured
    assert CASH.headers() == {'Authorization': f'Bearer {CASH_KEY}'}
    both = moxin.MoxinCredentials(7, 'pk_live_test', 'sk_live_test', CREDS.webhook_secret, cash_key=CASH_KEY)
    assert both.auth_mode == 'account'
    assert both.headers() == {'X-API-Key': 'pk_live_test', 'X-API-Secret': 'sk_live_test'}
    half = moxin.MoxinCredentials(7, 'pk_live_test', '', CREDS.webhook_secret, cash_key=CASH_KEY)
    assert half.auth_mode == 'cash'
    for broken in (
        moxin.MoxinCredentials(None, '', '', CREDS.webhook_secret, cash_key=CASH_KEY),
        moxin.MoxinCredentials(7, '', '', '', cash_key=CASH_KEY),
        moxin.MoxinCredentials(7, 'pk_live_test', '', CREDS.webhook_secret),
    ):
        assert not broken.configured
        with pytest.raises(moxin.MoxinError):
            broken.headers()


async def test_cash_key_creates_link_without_shop_id_and_with_timer(monkeypatch):
    calls = _transport(monkeypatch)
    result = await moxin.create_invoice(credentials=CASH, amount_rub=Decimal('100'), method_key='sbp',
        markup_pct=Decimal('2.5'), order_id='ttx_order', description='Test')
    request = calls[0]
    assert request.method == 'POST'
    assert str(request.url) == 'https://api.moxin.io/api/v1/merchant/payments'
    assert request.headers['Authorization'] == f'Bearer {CASH_KEY}'
    assert 'X-API-Key' not in request.headers and 'X-API-Secret' not in request.headers
    assert json.loads(request.content) == dict(
        amount='102.50', order_id='ttx_order', description='Test', expires_in_minutes=45)
    assert result['expires_at'] == datetime.fromisoformat(EXPIRES)
    assert result['provider_shop_id'] == 7


async def test_cash_key_link_from_another_shop_is_rejected(monkeypatch):
    _transport(monkeypatch, shop_id=8)
    with pytest.raises(moxin.MoxinError):
        await moxin.create_invoice(credentials=CASH, amount_rub=Decimal('100'), method_key='sbp',
            markup_pct=Decimal('2.5'), order_id='ttx_order', description='Test')


async def test_wrapped_link_response_is_accepted(monkeypatch):
    def handler(request):
        return httpx.Response(201, json={'payment': _link()})

    real_client = httpx.AsyncClient
    monkeypatch.setattr(moxin.httpx, 'AsyncClient',
        lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))
    result = await moxin.create_invoice(credentials=CASH, amount_rub=Decimal('100'), method_key='crypto',
        markup_pct=Decimal('2.5'), order_id='ttx_order', description='Test')
    assert result['payment_link_id'] == LINK_ID and result['expires_at'] is None


@pytest.mark.parametrize('credentials, path, header', [
    (CASH, f'/api/v1/payment-links/{LINK_ID}', 'Authorization'),
    (CREDS, f'/merchant/v1/payment-links/{LINK_ID}', 'X-API-Key'),
])
async def test_status_read_uses_the_active_auth_mode(monkeypatch, credentials, path, header):
    calls = _transport(monkeypatch, status=200)
    expected = moxin.ExpectedPayment(LINK_ID, 7, 'ttx_order', Decimal('102.50'))
    assert await moxin.get_payment_status(credentials, expected) == 'pending'
    assert calls[0].method == 'GET' and calls[0].url.path == path and header in calls[0].headers


# ─── Admin settings ──────────────────────────────────────────────────────────

async def test_admin_cash_key_is_encrypted_write_only_and_yields_to_account_keys(db, make_user):
    actor = await make_user()
    session = {'user_id': actor.id}
    out = await update_admin_payment_provider('moxin', AdminPaymentProviderUpdate(
        shop_id=17, cash_key=CASH_KEY, webhook_secret=CREDS.webhook_secret), db=db, session=session)
    assert out.cash_key_configured and out.auth_mode == 'cash' and out.ready is True
    assert not out.public_key_configured and not out.api_key_configured
    assert CASH_KEY not in out.model_dump_json()
    row = await db.get(ApplicationSecret, 'moxin_cash_key')
    assert row.category == SecretCategory.PAYMENTS and CASH_KEY not in row.ciphertext
    assert decrypt_secret(row.ciphertext, SecretCategory.PAYMENTS) == CASH_KEY

    out = await update_admin_payment_provider('moxin', AdminPaymentProviderUpdate(
        public_key='pk_live_test', api_key='sk_live_test'), db=db, session=session)
    assert out.auth_mode == 'account' and out.ready is True and out.cash_key_configured
    assert (await moxin.get_credentials(db)).auth_mode == 'account'

    out = await update_admin_payment_provider('moxin', AdminPaymentProviderUpdate(api_key=''), db=db, session=session)
    assert out.auth_mode == 'cash' and out.ready is True
    out = await update_admin_payment_provider('moxin', AdminPaymentProviderUpdate(cash_key=None), db=db, session=session)
    assert out.auth_mode is None and out.ready is False and not out.cash_key_configured


@pytest.mark.parametrize('field, value, detail', [
    ('webhook_secret', 'webhook-test-secret', 'invalid_moxin_webhook_secret'),
    ('webhook_secret', 'whsec_ with space', 'invalid_moxin_secret'),
    ('cash_key', 'sk_live_wrong_field', 'invalid_moxin_cash_key'),
    ('cash_key', 'dg_live_ключ', 'invalid_moxin_secret'),
])
async def test_admin_rejects_malformed_moxin_keys_without_echo(db, make_user, field, value, detail):
    actor = await make_user()
    with pytest.raises(HTTPException) as exc:
        await update_admin_payment_provider('moxin', AdminPaymentProviderUpdate(**{field: value}),
            db=db, session={'user_id': actor.id})
    assert exc.value.status_code == 422 and exc.value.detail == detail and value not in str(exc.value.detail)
    await db.rollback()
    assert await db.get(ApplicationSecret, 'moxin_' + field) is None


async def test_admin_payment_timeout_defaults_to_60_and_is_bounded(db, make_user):
    actor = await make_user()
    session = {'user_id': actor.id}
    out = await update_admin_payment_provider('moxin', AdminPaymentProviderUpdate(shop_id=17), db=db, session=session)
    assert out.payment_timeout_minutes == 60
    out = await update_admin_payment_provider('moxin', AdminPaymentProviderUpdate(payment_timeout_minutes=30),
        db=db, session=session)
    assert out.payment_timeout_minutes == 30 and (await moxin.get_credentials(db)).payment_timeout_minutes == 30
    out = await update_admin_payment_provider('moxin', AdminPaymentProviderUpdate(payment_timeout_minutes=None),
        db=db, session=session)
    assert out.payment_timeout_minutes == 60
    for value in (4, 10081, '60', 60.5):
        with pytest.raises(ValidationError):
            AdminPaymentProviderUpdate(payment_timeout_minutes=value)
    for boundary in (5, 10080):
        assert AdminPaymentProviderUpdate(payment_timeout_minutes=boundary).payment_timeout_minutes == boundary
    with pytest.raises(HTTPException) as exc:
        await update_admin_payment_provider('platega', AdminPaymentProviderUpdate(payment_timeout_minutes=30),
            db=db, session=session)
    assert exc.value.detail == 'moxin_fields_only'
    platega = await update_admin_payment_provider('platega', AdminPaymentProviderUpdate(), db=db, session=session)
    assert platega.payment_timeout_minutes is None and platega.auth_mode is None and platega.ready is None


async def test_admin_http_contract_for_cash_key_settings(db, client, make_user, cabinet_auth, monkeypatch):
    monkeypatch.setattr('app.services.telegram_auth.is_admin_telegram_id', lambda _: True)
    admin = await make_user(telegram_id=500300001)
    res = await client.patch('/api/admin/payment-providers/moxin', headers=cabinet_auth(admin), json={
        'shop_id': 17, 'cash_key': CASH_KEY, 'webhook_secret': CREDS.webhook_secret, 'payment_timeout_minutes': 90})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body['cash_key_configured'] and body['auth_mode'] == 'cash' and body['ready'] is True
    assert body['payment_timeout_minutes'] == 90 and CASH_KEY not in res.text
    bad = await client.patch('/api/admin/payment-providers/moxin', headers=cabinet_auth(admin),
        json={'payment_timeout_minutes': 1})
    assert bad.status_code == 422


# ─── Checkout and confirmation ───────────────────────────────────────────────

async def test_cabinet_creation_with_cash_key_returns_and_stores_expiry(
    db, client, make_user, cabinet_auth, monkeypatch,
):
    await _cash_configured(db, timeout=30)
    await _method(db, 'sbp')
    user = await make_user(telegram_id=500300002)
    calls = []

    async def response(method, path, credentials, **kwargs):
        calls.append((path, kwargs['json'], credentials.auth_mode))
        body = kwargs['json']
        return moxin.PaymentLink.model_validate(_link(
            id=str(uuid4()), amount=body['amount'], order_id=body['order_id'], expires_at=EXPIRES))

    monkeypatch.setattr(moxin, '_request', response)
    res = await client.post('/api/me/balance/topup/moxin', json={'amount': '100.00', 'method_key': 'sbp'},
        headers=cabinet_auth(user))
    assert res.status_code == 200, res.text
    assert datetime.fromisoformat(res.json()['expires_at']) == datetime.fromisoformat(EXPIRES)
    path, body, mode = calls[0]
    assert path == '/api/v1/merchant/payments' and mode == 'cash'
    assert 'shop_id' not in body and body['expires_in_minutes'] == 30
    payment = (await db.scalars(select(Payment))).one()
    assert payment.provider_expires_at == datetime.fromisoformat(EXPIRES) and payment.provider_shop_id == 7


async def test_creation_without_any_auth_key_is_not_configured(db, client, make_user, cabinet_auth):
    db.add(PaymentProviderSettings(provider='moxin', webhook_path='/api/moxin', shop_id=7))
    await set_secret(db, 'moxin_webhook_secret', SecretCategory.PAYMENTS, CREDS.webhook_secret)
    await db.commit()
    await _method(db, 'sbp')
    user = await make_user(telegram_id=500300003)
    res = await client.post('/api/me/balance/topup/moxin', json={'amount': '100.00', 'method_key': 'sbp'},
        headers=cabinet_auth(user))
    assert res.status_code == 503 and res.json()['detail'] == 'moxin_not_configured'


def _webhook(**overrides):
    data = {'payment_link_id': LINK_ID, 'id': LINK_ID, 'shop_id': 7, 'order_id': 'ttx_order',
            'amount': '102.50', 'merchant_credit': '97.38', 'status': 'paid', 'paid_at': '2026-09-17T18:00:00+03:00'}
    data.update(overrides)
    return json.dumps({'event': 'payment.succeeded', 'data': data}).encode()


async def _forbid_provider_reads(monkeypatch):
    async def _no_request(*args, **kwargs):
        raise AssertionError('provider must not be called')

    monkeypatch.setattr(moxin, '_request', _no_request)


async def test_cash_mode_signed_webhook_confirms_and_credits_once(db, client, make_user, monkeypatch):
    await _cash_configured(db)
    user = await make_user()
    payment = await _payment(db, user)
    queued = []
    monkeypatch.setattr(payment_checker.payment_checker, 'request_check', queued.append)
    await _forbid_provider_reads(monkeypatch)

    body = _webhook()
    res = await client.post('/api/moxin', content=body, headers={'X-Webhook-Signature': _sign(body)})
    assert res.status_code == 200 and queued == [payment.id]
    await db.refresh(payment)
    assert payment.provider_confirmed_status == 'paid' and payment.status == 'pending'

    assert await payment_checker.check_payment_by_id(payment.id, 'webhook') == 'completed'
    again = await client.post('/api/moxin', content=body, headers={'X-Webhook-Signature': _sign(body)})
    assert again.status_code == 200
    assert await payment_checker.check_payment_by_id(payment.id, 'webhook') == 'completed'
    await db.refresh(user)
    await db.refresh(payment)
    assert payment.status == 'completed' and payment.confirmation_method == 'webhook'
    assert user.balance == Decimal('100')


@pytest.mark.parametrize('overrides', [
    {'amount': '102.49'}, {'amount': 'NaN'}, {'amount': None}, {'order_id': 'other'}, {'status': 'pending'},
    {'shop_id': '7'}, {'id': str(uuid4())}, {'payment_link_id': None, 'id': str(uuid4())},
])
async def test_cash_mode_webhook_mismatch_never_confirms(db, client, make_user, monkeypatch, overrides):
    await _cash_configured(db)
    user = await make_user()
    payment = await _payment(db, user)
    monkeypatch.setattr(payment_checker.payment_checker, 'request_check', lambda _: pytest.fail('Must not queue'))
    body = _webhook(**overrides)
    res = await client.post('/api/moxin', content=body, headers={'X-Webhook-Signature': _sign(body)})
    assert res.status_code in (200, 400)
    await db.refresh(payment)
    await db.refresh(user)
    assert payment.provider_confirmed_status is None and payment.status == 'pending' and user.balance == 0


async def test_cash_mode_unsigned_webhook_is_rejected(db, client, make_user, monkeypatch):
    await _cash_configured(db)
    user = await make_user()
    payment = await _payment(db, user)
    monkeypatch.setattr(payment_checker.payment_checker, 'request_check', lambda _: pytest.fail('Must not queue'))
    body = _webhook()
    res = await client.post('/api/moxin', content=body, headers={'X-Webhook-Signature': '0' * 64})
    assert res.status_code == 400
    await db.refresh(payment)
    assert payment.provider_confirmed_status is None


async def test_account_mode_webhook_still_requires_api_confirmation(db, client, make_user, monkeypatch):
    await _configured(db)
    await set_secret(db, 'moxin_cash_key', SecretCategory.PAYMENTS, CASH_KEY)
    await db.commit()
    user = await make_user()
    payment = await _payment(db, user)
    queued = []
    monkeypatch.setattr(payment_checker.payment_checker, 'request_check', queued.append)
    body = _webhook()
    res = await client.post('/api/moxin', content=body, headers={'X-Webhook-Signature': _sign(body)})
    assert res.status_code == 200 and queued == [payment.id]
    await db.refresh(payment)
    assert payment.provider_confirmed_status is None


async def test_cash_mode_status_refusal_keeps_payment_pending(db, make_user, monkeypatch):
    await _cash_configured(db)
    user = await make_user()
    payment = await _payment(db, user)

    async def refused(*args, **kwargs):
        raise moxin.MoxinError('moxin_provider_error')

    monkeypatch.setattr(moxin, '_request', refused)
    assert await payment_checker.check_payment_by_id(payment.id, 'auto_check') == 'error'
    await db.refresh(payment)
    assert payment.status == 'pending' and payment.provider_confirmed_status is None


async def test_poller_counts_timeout_from_provider_link_expiry(db, make_user, monkeypatch):
    await _cash_configured(db)
    user = await make_user()
    old = datetime.now(timezone.utc) - timedelta(hours=settings.payment_check_max_hours + 2)
    payable = await _payment(db, user)
    payable.created_at = old
    payable.provider_expires_at = datetime.now(timezone.utc) - timedelta(hours=1)
    expired = Payment(user_id=user.id, amount=Decimal('100'), provider='moxin', payment_type='balance',
        currency='RUB', status='pending', payment_method='sbp', external_id=str(uuid4()),
        provider_amount=Decimal('102.50'), provider_shop_id=7, provider_order_id='ttx_other', created_at=old,
        provider_expires_at=old + timedelta(minutes=60))
    db.add(expired)
    await db.commit()

    async def still_pending(*args, **kwargs):
        return moxin.PaymentLink.model_validate(_link())

    monkeypatch.setattr(moxin, '_request', still_pending)
    await payment_checker._run_once()
    await db.refresh(payable)
    await db.refresh(expired)
    assert payable.status == 'pending'
    assert expired.status == 'failed' and expired.confirmation_method == 'timeout'
