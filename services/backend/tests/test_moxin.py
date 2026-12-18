import hashlib
import hmac
import json
from decimal import Decimal
from uuid import uuid4

import httpx
import pytest
from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from app.api.v1.admin_payment_providers import (
    AdminPaymentProviderUpdate, update_admin_payment_provider,
)
from app.config import settings
from app.models import ApplicationSecret, Payment, PaymentMethod, PaymentProviderSettings, Plan, PlanPeriod
from app.services import moxin, payment_checker, payment_methods
from app.services.health import health
from app.services.secret_encryption import SecretCategory, decrypt_secret
from app.services.secret_store import set_secret

LINK_ID = '9c0526fe-0e45-423d-91ca-368e98b8ea96'
CREDS = moxin.MoxinCredentials(7, 'pk_live_test', 'sk_live_test', 'whsec_webhook_test_secret')


def test_moxin_payment_method_default_names():
    assert payment_methods.default_display_names('moxin', 'sbp') == ('SBP', 'SBP')
    assert payment_methods.default_display_names('moxin', 'crypto') == ('CRYPTO', 'CRYPTO')


def _link(**overrides):
    data = dict(id=LINK_ID, shop_id=7, order_id='ttx_order', amount='102.50', currency='RUB',
                status='pending', payer_amount='105.00', checkout_url=f'https://moxin.io/pay/{LINK_ID}')
    data.update(overrides)
    return data


def _sign(body):
    return hmac.new(CREDS.webhook_secret.encode(), body, hashlib.sha256).hexdigest()


def test_raw_webhook_signature_is_required_and_byte_exact():
    body = b'{ "event": "payment.succeeded" }'
    signature = _sign(body)
    assert moxin.verify_webhook_signature(body, signature, CREDS.webhook_secret)
    assert moxin.verify_webhook_signature(body, signature.upper(), CREDS.webhook_secret)
    for bad in (None, '', 'a' * 64, '\u2603' * 64, signature[:-1]):
        assert not moxin.verify_webhook_signature(body, bad, CREDS.webhook_secret)
    assert not moxin.verify_webhook_signature(body + b' ', signature, CREDS.webhook_secret)
    assert not moxin.verify_webhook_signature(body, signature, '')


@pytest.mark.parametrize('method_key', ['sbp', 'crypto'])
async def test_api_uses_two_keys_shop_rub_markup_and_hosted_checkout(monkeypatch, method_key):
    calls = []
    def handler(request):
        calls.append(request)
        return httpx.Response(201, json=_link())
    real_client = httpx.AsyncClient
    monkeypatch.setattr(moxin.httpx, 'AsyncClient', lambda **kw: real_client(transport=httpx.MockTransport(handler), **kw))
    result = await moxin.create_invoice(credentials=CREDS, amount_rub=Decimal('100'),
        method_key=method_key, markup_pct=Decimal('2.5'), order_id='ttx_order', description='Test')
    assert str(calls[0].url) == 'https://api.moxin.io/merchant/v1/payment-links'
    assert calls[0].headers['X-API-Key'] == CREDS.public_key
    assert calls[0].headers['X-API-Secret'] == CREDS.api_key
    assert json.loads(calls[0].content) == dict(
        shop_id=7, amount='102.50', order_id='ttx_order', description='Test', expires_in_minutes=60,
    )
    assert result['display_amount'] == Decimal('105.00')
    assert result['provider_amount'] == Decimal('102.50')
    assert result['display_currency'] == 'RUB'
    assert result['method_key'] == method_key
    assert result['qr_data']


@pytest.mark.parametrize('overrides', [
    {'checkout_url': ''}, {'checkout_url': 'http://moxin.io/pay/1'},
    {'checkout_url': 'https://evil.test/pay/1'}, {'checkout_url': 'https://moxin.io:invalid/pay/1'},
    {'shop_id': 8}, {'order_id': 'other'}, {'amount': '99.00'}, {'currency': 'USD'}, {'status': 'paid'},
])
async def test_invalid_invoice_is_rejected(monkeypatch, overrides):
    async def response(*args, **kwargs):
        return moxin.PaymentLink.model_validate(_link(**overrides))
    monkeypatch.setattr(moxin, '_request', response)
    with pytest.raises(moxin.MoxinError):
        await moxin.create_invoice(credentials=CREDS, amount_rub=Decimal('100'), method_key='sbp',
            markup_pct=Decimal('2.5'), order_id='ttx_order', description='Test')


async def test_legacy_provider_checkout_domain_is_still_accepted(monkeypatch):
    async def response(*args, **kwargs):
        return moxin.PaymentLink.model_validate(_link(checkout_url=f'https://datagio.finance/pay/{LINK_ID}'))
    monkeypatch.setattr(moxin, '_request', response)
    result = await moxin.create_invoice(credentials=CREDS, amount_rub=Decimal('100'), method_key='sbp',
        markup_pct=Decimal('2.5'), order_id='ttx_order', description='Test')
    assert result['url'] == f'https://datagio.finance/pay/{LINK_ID}'


async def test_invalid_invoice_detail_names_fields_and_checkout_host(monkeypatch):
    async def response(*args, **kwargs):
        return moxin.PaymentLink.model_validate(
            _link(checkout_url='https://checkout.example/pay/1', amount='99.00')
        )
    monkeypatch.setattr(moxin, '_request', response)
    with pytest.raises(moxin.MoxinError) as exc:
        await moxin.create_invoice(credentials=CREDS, amount_rub=Decimal('100'), method_key='sbp',
            markup_pct=Decimal('2.5'), order_id='ttx_order', description='Test')
    assert str(exc.value) == 'moxin_invalid_invoice'
    assert exc.value.detail == 'fields=checkout_url,amount checkout_host=checkout.example'


@pytest.mark.parametrize('status_code,headers,body,detail', [
    (308, {'location': 'https://api.example/merchant/v1/payment-links'}, None,
     'http=308 location=https://api.example/merchant/v1/payment-links'),
    (401, {}, {'error': {'code': 'common.err.unauthorized', 'message': 'unauthorized'}},
     'http=401 code=common.err.unauthorized message=unauthorized'),
])
async def test_provider_error_detail_has_status_and_provider_code(monkeypatch, status_code, headers, body, detail):
    real_client = httpx.AsyncClient
    transport = httpx.MockTransport(lambda r: httpx.Response(status_code, headers=headers, json=body))
    monkeypatch.setattr(moxin.httpx, 'AsyncClient', lambda **kw: real_client(transport=transport, **kw))
    with pytest.raises(moxin.MoxinError) as exc:
        await moxin._request('POST', '/merchant/v1/payment-links', CREDS, json={})
    assert str(exc.value) == 'moxin_provider_error'
    assert exc.value.detail == detail
    assert CREDS.api_key not in exc.value.detail


@pytest.mark.parametrize('status_code,body', [(401, {}), (500, {}), (200, {}), (200, {'id': 'bad'})])
async def test_provider_errors_are_safe(monkeypatch, status_code, body):
    real_client = httpx.AsyncClient
    transport = httpx.MockTransport(lambda r: httpx.Response(status_code, json=body))
    monkeypatch.setattr(moxin.httpx, 'AsyncClient', lambda **kw: real_client(transport=transport, **kw))
    with pytest.raises(moxin.MoxinError) as exc:
        await moxin._request('GET', '/merchant/v1/payment-links/' + LINK_ID, CREDS)
    assert str(exc.value) == 'moxin_provider_error'
    assert CREDS.api_key not in str(exc.value)


@pytest.mark.parametrize('overrides', [
    {'id': str(uuid4())}, {'shop_id': 9}, {'order_id': 'other'}, {'amount': '1.00'}, {'currency': 'USD'},
    {'status': 'unknown'},
])
async def test_paid_status_requires_matching_identity_amount_and_currency(monkeypatch, overrides):
    async def response(*args, **kwargs):
        return moxin.PaymentLink.model_validate(_link(**{'status': 'paid', **overrides}))
    monkeypatch.setattr(moxin, '_request', response)
    with pytest.raises(moxin.MoxinError):
        await moxin.get_payment_status(CREDS, moxin.ExpectedPayment(LINK_ID, 7, 'ttx_order', Decimal('102.50')))


async def _configured(db):
    db.add(PaymentProviderSettings(provider='moxin', webhook_path='/api/moxin', shop_id=7))
    for field, value in [('public_key', CREDS.public_key), ('api_key', CREDS.api_key), ('webhook_secret', CREDS.webhook_secret)]:
        await set_secret(db, 'moxin_' + field, SecretCategory.PAYMENTS, value)
    await db.commit()


@pytest.fixture(autouse=True)
def _isolate(monkeypatch):
    async def no_maintenance(*args, **kwargs):
        return False
    monkeypatch.setattr('app.middleware.maintenance.is_maintenance_active', no_maintenance)
    monkeypatch.setattr(health, 'remnawave_online', True)
    monkeypatch.setattr(settings, 'payment_recreate_cooldown_seconds', 0)


async def _method(db, key='sbp', scope='both', enabled=True):
    method = PaymentMethod(provider='moxin', method_key=key, display_name_ru='Moxin',
        display_name_en='Moxin', scope=scope, enabled=enabled, priority=1, min_amount_rub=10,
        markup_percent=Decimal('2.5'))
    db.add(method)
    await db.commit()
    return method


async def test_admin_secrets_are_encrypted_write_only_clearable_and_db_only(db, make_user):
    actor = await make_user()
    out = await update_admin_payment_provider('moxin', AdminPaymentProviderUpdate(
        shop_id=7, public_key=CREDS.public_key, api_key=CREDS.api_key, webhook_secret=CREDS.webhook_secret,
    ), db=db, session={'user_id': actor.id})
    assert out.shop_id == 7 and out.public_key_configured and out.api_key_configured and out.webhook_secret_configured
    assert not out.merchant_id_configured
    serialized = out.model_dump_json()
    for field, value in [('public_key', CREDS.public_key), ('api_key', CREDS.api_key), ('webhook_secret', CREDS.webhook_secret)]:
        assert value not in serialized
        row = await db.get(ApplicationSecret, 'moxin_' + field)
        assert row.category == SecretCategory.PAYMENTS
        assert value not in row.ciphertext
        assert decrypt_secret(row.ciphertext, SecretCategory.PAYMENTS) == value
    await update_admin_payment_provider('moxin', AdminPaymentProviderUpdate(shop_id=8), db=db, session={'user_id': actor.id})
    creds = await moxin.get_credentials(db)
    assert creds.shop_id == 8 and creds.api_key == CREDS.api_key
    out = await update_admin_payment_provider('moxin', AdminPaymentProviderUpdate(api_key=''), db=db, session={'user_id': actor.id})
    assert not out.api_key_configured
    assert not (await moxin.get_credentials(db)).configured


async def test_moxin_webhook_path_cannot_collide_with_another_provider(db, make_user):
    actor = await make_user()
    with pytest.raises(HTTPException) as exc:
        await update_admin_payment_provider('moxin', AdminPaymentProviderUpdate(webhook_path='/api/platega'),
            db=db, session={'user_id': actor.id})
    assert exc.value.status_code == 409


@pytest.mark.parametrize('key', ['sbp', 'crypto'])
@pytest.mark.parametrize('surface', ['cabinet-topup', 'bot-topup', 'cabinet-subscription', 'bot-subscription', 'shortfall'])
async def test_creation_persists_reference_and_original_amount_on_all_surfaces(
    db, client, make_user, cabinet_auth, internal_auth, monkeypatch, key, surface,
):
    await _configured(db)
    await _method(db, key)
    user = await make_user(telegram_id=500200001, language_code='en')
    calls = []
    async def response(method, path, credentials, **kwargs):
        calls.append((path, kwargs['json']))
        body = kwargs['json']
        return moxin.PaymentLink.model_validate(_link(
            id=str(uuid4()), amount=body['amount'], order_id=body['order_id'], payer_amount=body['amount']))
    monkeypatch.setattr(moxin, '_request', response)
    if 'subscription' in surface or surface == 'shortfall':
        plan = Plan(name='moxin-plan', name_ru='Plan', name_en='Plan', price=Decimal('100'),
            duration_days=30, plan_type='periodic', device_limit_default=3, is_active=True)
        db.add(plan)
        await db.flush()
        period = PlanPeriod(plan_id=plan.id, duration_days=30, price=Decimal('100'))
        db.add(period)
        await db.commit()
        body = {'plan_id': plan.id, 'period_id': period.id, 'method_key': key}
    else:
        body = {'amount': '100.00', 'method_key': key}
    if surface == 'shortfall':
        body.pop('method_key')
        body.update(payment_provider='moxin', payment_method=key)
        path = '/api/me/subscription/purchase/topup-shortfall'
    elif surface.startswith('bot'):
        body['telegram_id'] = user.telegram_id
        if 'amount' in body:
            body['amount_rub'] = body.pop('amount')
        path = '/api/payments/moxin/' + ('topup' if surface.endswith('topup') else 'create')
    else:
        path = '/api/me/' + ('balance/topup/moxin' if surface.endswith('topup') else 'subscription/purchase/moxin')
    res = await client.post(path, json=body, headers=internal_auth if surface.startswith('bot') else cabinet_auth(user))
    assert res.status_code == 200, res.text
    payments = list((await db.scalars(select(Payment))).all())
    assert len(payments) == 1
    payment = payments[0]
    assert payment.provider == 'moxin' and payment.payment_method == key and payment.status == 'pending'
    assert payment.amount == Decimal('100') and payment.provider_amount == Decimal('102.50')
    assert payment.provider_shop_id == 7 and payment.provider_order_id.startswith('ttx_')
    assert payment.external_id == res.json().get('payment_link_id', payment.external_id)
    assert res.json()['payment_uuid'] == str(payment.uuid)
    if not surface.startswith('bot'):
        detail = await client.get(f"/api/me/payments/{res.json()['payment_uuid']}", headers=cabinet_auth(user))
        assert detail.status_code == 200 and detail.json()['id'] == payment.id
    assert calls[0][0] == '/merchant/v1/payment-links'
    assert calls[0][1]['description'].startswith('Account ')
    if surface != 'shortfall':
        assert res.json()['rub_amount'] == '100.00'
        assert res.json()['display_currency'] == 'RUB'


@pytest.mark.parametrize('scope,enabled,expected', [('bot', True, 503), ('site', False, 503), ('site', True, 503)])
async def test_creation_requires_enabled_scoped_method_and_configuration(db, client, make_user, cabinet_auth, scope, enabled, expected):
    await _method(db, scope=scope, enabled=enabled)
    user = await make_user()
    res = await client.post('/api/me/balance/topup/moxin', json={'amount': '100'}, headers=cabinet_auth(user))
    assert res.status_code == expected
    assert list((await db.scalars(select(Payment))).all()) == []


async def test_creation_failure_before_dispatch_marks_reservation_failed(db, client, make_user, cabinet_auth, monkeypatch):
    await _configured(db)
    await _method(db)
    user = await make_user()
    async def fail(*args, **kwargs):
        raise moxin.MoxinError('moxin_provider_error')
    monkeypatch.setattr(moxin, '_request', fail)
    res = await client.post('/api/me/balance/topup/moxin', json={'amount': '100'}, headers=cabinet_auth(user))
    assert res.status_code == 502 and res.json()['detail'] == 'payment_provider_error'
    payments = list((await db.scalars(select(Payment))).all())
    assert len(payments) == 1 and payments[0].status == "failed"


@pytest.mark.parametrize('body', [{'amount': '0'}, {'amount': '-1'}, {'amount': 'NaN'}, {'amount': '1.001'}, {'amount': '100', 'method_key': 'card'}])
async def test_bad_creation_input_is_rejected(client, make_user, cabinet_auth, body):
    user = await make_user()
    response = await client.post('/api/me/balance/topup/moxin', json=body, headers=cabinet_auth(user))
    assert response.status_code == 422


async def _payment(db, user):
    payment = Payment(user_id=user.id, amount=Decimal('100'), provider='moxin', payment_type='balance',
        currency='RUB', status='pending', payment_method='sbp', external_id=LINK_ID,
        provider_amount=Decimal('102.50'), provider_shop_id=7, provider_order_id='ttx_order')
    db.add(payment)
    await db.commit()
    return payment


async def test_signed_webhook_only_queues_api_confirmation_and_is_idempotent(db, client, make_user, monkeypatch):
    await _configured(db)
    user = await make_user()
    payment = await _payment(db, user)
    queued = []
    monkeypatch.setattr(payment_checker.payment_checker, 'request_check', queued.append)
    body = json.dumps({'event': 'payment.succeeded', 'data': {'payment_link_id': LINK_ID, 'shop_id': 7, 'status': 'paid'}}).encode()
    response = await client.post('/api/moxin', content=body, headers={'X-Webhook-Signature': _sign(body)})
    assert response.status_code == 200 and queued == [payment.id]
    await db.refresh(payment)
    await db.refresh(user)
    assert payment.status == 'pending' and user.balance == 0 and payment.status_check_requested_at
    payment.status = 'completed'
    await db.commit()
    repeated = await client.post('/api/moxin', content=body, headers={'X-Webhook-Signature': _sign(body)})
    assert repeated.status_code == 200 and queued == [payment.id]


async def test_webhook_rejects_bad_signature_malformed_body_and_wrong_shop(db, client, make_user, monkeypatch):
    await _configured(db)
    user = await make_user()
    await _payment(db, user)
    monkeypatch.setattr(payment_checker.payment_checker, 'request_check', lambda _: pytest.fail('Must not queue'))
    bad = await client.post('/api/moxin', content=b'{}', headers={'X-Webhook-Signature': 'bad'})
    assert bad.status_code == 400
    for body in (b'[]', b'{', json.dumps({'event': 'payment.succeeded', 'data': {'id': LINK_ID, 'shop_id': 8}}).encode()):
        res = await client.post('/api/moxin', content=body, headers={'X-Webhook-Signature': _sign(body)})
        assert res.status_code == 400
    oversized = b' ' * 65537
    assert (await client.post('/api/moxin', content=oversized)).status_code == 413


async def test_dynamic_webhook_path(db, client):
    await _configured(db)
    row = await db.get(PaymentProviderSettings, 'moxin')
    row.webhook_path = '/api/custom/moxin'
    await db.commit()
    assert (await client.get('/api/custom/moxin')).json() == {'ok': True}
    body = json.dumps({'event': 'ignored', 'data': {}}).encode()
    res = await client.post('/api/custom/moxin', content=body, headers={'X-Webhook-Signature': _sign(body)})
    assert res.status_code == 200


@pytest.mark.parametrize('status', ['paid', 'pending', 'expired', 'canceled', 'failed'])
async def test_checker_confirms_via_api_and_credits_once(db, make_user, monkeypatch, status):
    await _configured(db)
    user = await make_user()
    payment = await _payment(db, user)
    factory = async_sessionmaker(db.bind, expire_on_commit=False)
    monkeypatch.setattr(payment_checker, 'AsyncSessionFactory', factory)
    async def response(*args, **kwargs):
        return moxin.PaymentLink.model_validate(_link(status=status))
    monkeypatch.setattr(moxin, '_request', response)
    result = await payment_checker.check_payment_by_id(payment.id, 'manual_check')
    await db.refresh(user)
    await db.refresh(payment)
    expected = 'completed' if status == 'paid' else 'pending' if status == 'pending' else 'failed'
    assert result == expected and payment.status == expected
    assert user.balance == (Decimal('100') if status == 'paid' else 0)
    if status == 'paid':
        assert await payment_checker.check_payment_by_id(payment.id, 'webhook') == 'completed'
        await db.refresh(user)
        assert user.balance == Decimal('100')


async def test_checker_mismatch_never_credits_and_ownership_check_is_enforced(db, client, make_user, cabinet_auth, monkeypatch):
    await _configured(db)
    user = await make_user()
    other = await make_user()
    payment = await _payment(db, user)
    monkeypatch.setattr(payment_checker, 'AsyncSessionFactory', async_sessionmaker(db.bind, expire_on_commit=False))
    async def response(*args, **kwargs):
        return moxin.PaymentLink.model_validate(_link(status='paid', amount='1.00'))
    monkeypatch.setattr(moxin, '_request', response)
    res = await client.post(f'/api/me/subscription/payment/moxin/{payment.id}/check', headers=cabinet_auth(other))
    assert res.status_code == 404
    assert await payment_checker.check_payment_by_id(payment.id, 'manual_check') == 'error'
    await db.refresh(user)
    await db.refresh(payment)
    assert user.balance == 0 and payment.status == 'pending'


async def test_moxin_surfaces_require_authentication(client):
    for path, body, status in [
        ('/api/me/balance/topup/moxin', {'amount': '100'}, 401),
        ('/api/me/subscription/purchase/moxin', {'plan_id': 1, 'period_id': 1}, 401),
        ('/api/payments/moxin/topup', {'telegram_id': 1, 'amount_rub': '100'}, 403),
        ('/api/payments/moxin/create', {'telegram_id': 1, 'plan_id': 1}, 403),
    ]:
        assert (await client.post(path, json=body)).status_code == status
    assert (await client.get('/api/admin/payment-providers/moxin')).status_code == 401


@pytest.mark.parametrize("template", ["{db_number", "{db_number.__class__}", "{email:1000000000}", "{telegram_id!r}"])
def test_description_templates_reject_invalid_or_extended_formatting(template):
    from app.services.payment_provider_settings import validate_template

    with pytest.raises(ValueError):
        validate_template(template)


@pytest.mark.parametrize('field', ['public_key', 'api_key', 'webhook_secret'])
async def test_secret_validation_does_not_echo_values(client, make_user, cabinet_auth, monkeypatch, field):
    user = await make_user(telegram_id=500200009)
    monkeypatch.setattr('app.services.telegram_auth.is_admin_telegram_id', lambda _: True)
    value = 'oversized-private-value-' * 200
    res = await client.patch('/api/admin/payment-providers/moxin', json={field: value}, headers=cabinet_auth(user))
    assert res.status_code == 422
    assert res.json()['detail'] == 'invalid_payment_provider_secret'
    assert value not in res.text and 'oversized-private-value' not in res.text
