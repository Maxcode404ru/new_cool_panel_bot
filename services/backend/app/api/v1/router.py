from fastapi import APIRouter

from .admin import router as admin_router
from .admin_broadcasts import router as admin_broadcasts_router
from .admin_bulk_actions import router as admin_bulk_actions_router
from .admin_campaigns import router as admin_campaigns_router
from .admin_commerce import router as admin_commerce_router
from .admin_documents import router as admin_documents_router
from .admin_employees import router as admin_employees_router
from .admin_external_auth import router as admin_external_auth_router
from .admin_integrations import router as admin_integrations_router
from .admin_backup import router as admin_backup_router
from .admin_information import router as admin_information_router
from .admin_locations import router as admin_locations_router
from .admin_settings import router as admin_settings_router
from .admin_faq import router as admin_faq_router
from .admin_migrations import router as admin_migrations_router
from .admin_payment_methods import router as admin_payment_methods_router
from .admin_payments import router as admin_payments_router
from .admin_invoice_reconciliation import router as admin_invoice_reconciliation_router
from .admin_payment_providers import router as admin_payment_providers_router
from .admin_nodes import router as admin_nodes_router
from .admin_remnawave import router as admin_remnawave_router
from .admin_plans import router as admin_plans_router
from .admin_subscription_abuse import router as admin_subscription_abuse_router
from .admin_privileges import router as admin_privileges_router
from .admin_promo import router as admin_promo_router
from .admin_promo_offers import router as admin_promo_offers_router
from .admin_stats import router as admin_stats_router
from .admin_support import router as admin_support_router
from .admin_users import router as admin_users_router
from .admin_user_subscription import router as admin_user_subscription_router
from .admin_user_devices import router as admin_user_devices_router
from .admin_user_balance import router as admin_user_balance_router
from .auth import router as auth_router
from .branding import router as branding_router
from .exchange_rate import router as exchange_rate_router
from .external_auth import router as external_auth_router
from .flags import router as flags_router
from .health import router as health_router
from .information import router as information_router
from .maintenance import router as maintenance_router
from .internal_auth import router as internal_auth_router
from .internal_bot import router as internal_bot_router
from .internal_payment_methods import router as internal_payment_methods_router
from .me import router as me_router
from .me_integrations import router as me_integrations_router
from .me_notifications import router as me_notifications_router
from .me_payments import router as me_payments_router
from .me_2328pay import router as me_2328pay_router
from .me_anore import router as me_anore_router
from .me_rollypay import router as me_rollypay_router
from .me_cispay import router as me_cispay_router
from .payments_2328pay import router as payments_2328pay_router
from .payments_anore import router as payments_anore_router
from .payments_rollypay import router as payments_rollypay_router
from .payments_cispay import router as payments_cispay_router
from .me_balance_history import router as me_balance_history_router
from .me_payment_details import router as me_payment_details_router
from .me_referral import router as me_referral_router
from .me_subscription import router as me_subscription_router
from .me_support import router as me_support_router
from .payment_methods import router as payment_methods_router
from .payments import router as payments_router
from .plans import router as plans_router
from .promo import router as promo_router
from .promo_offers import router as promo_offers_router
from .referral import router as referral_router
from .system import router as system_router
from .turnstile import router as turnstile_router
from .users import router as users_router
from .version import router as version_router

api_router = APIRouter(prefix="/api")

api_router.include_router(health_router)
api_router.include_router(auth_router)
api_router.include_router(branding_router)
api_router.include_router(flags_router)
api_router.include_router(payment_methods_router)
api_router.include_router(external_auth_router)
api_router.include_router(internal_auth_router)
api_router.include_router(internal_bot_router)
api_router.include_router(internal_payment_methods_router)
api_router.include_router(admin_router)
api_router.include_router(admin_stats_router)
api_router.include_router(admin_users_router)
api_router.include_router(admin_user_subscription_router)
api_router.include_router(admin_user_devices_router)
api_router.include_router(admin_user_balance_router)
api_router.include_router(admin_subscription_abuse_router)
api_router.include_router(admin_nodes_router)
api_router.include_router(admin_locations_router)
api_router.include_router(admin_support_router)
api_router.include_router(admin_broadcasts_router)
api_router.include_router(admin_bulk_actions_router)
api_router.include_router(admin_campaigns_router)
api_router.include_router(admin_commerce_router)
api_router.include_router(admin_documents_router)
api_router.include_router(admin_employees_router)
api_router.include_router(admin_faq_router)
api_router.include_router(admin_plans_router)
api_router.include_router(admin_privileges_router)
api_router.include_router(admin_promo_router)
api_router.include_router(admin_promo_offers_router)
api_router.include_router(admin_external_auth_router)
api_router.include_router(admin_integrations_router)
api_router.include_router(admin_backup_router)
api_router.include_router(admin_information_router)
api_router.include_router(admin_settings_router)
api_router.include_router(admin_migrations_router)
api_router.include_router(admin_payment_methods_router)
api_router.include_router(admin_payments_router)
api_router.include_router(admin_invoice_reconciliation_router)
api_router.include_router(admin_payment_providers_router)
api_router.include_router(admin_remnawave_router)
api_router.include_router(me_router)
api_router.include_router(me_subscription_router)
api_router.include_router(me_payments_router)
api_router.include_router(me_2328pay_router)
api_router.include_router(me_anore_router)
api_router.include_router(me_rollypay_router)
api_router.include_router(me_cispay_router)
api_router.include_router(payments_2328pay_router)
api_router.include_router(payments_anore_router)
api_router.include_router(payments_rollypay_router)
api_router.include_router(payments_cispay_router)
api_router.include_router(me_balance_history_router)
api_router.include_router(me_payment_details_router)
api_router.include_router(me_referral_router)
api_router.include_router(me_support_router)
api_router.include_router(me_notifications_router)
api_router.include_router(me_integrations_router)
api_router.include_router(information_router)
api_router.include_router(maintenance_router)
api_router.include_router(users_router)
api_router.include_router(plans_router)
api_router.include_router(exchange_rate_router)
api_router.include_router(system_router)
api_router.include_router(turnstile_router)
api_router.include_router(promo_router)
api_router.include_router(promo_offers_router)
api_router.include_router(referral_router)
api_router.include_router(payments_router)
api_router.include_router(version_router)
