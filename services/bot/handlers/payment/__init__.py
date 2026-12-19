"""Payment flows, split by user-facing flow. `router` keeps the same name the
dispatcher registered before the split."""

from aiogram import Router

from handlers.payment import devices, gifts, providers, stars, topup

router = Router()
router.include_router(topup.router)
router.include_router(devices.router)
router.include_router(stars.router)
router.include_router(providers.router)
router.include_router(gifts.router)
