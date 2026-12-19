import html
from decimal import Decimal, InvalidOperation

from aiogram.types import InputRichMessage

from utils.helpers import plan_display_name, plan_traffic_label

CATALOG_PAGE_BYTES = 24_000
CATALOG_PAGE_PLANS = 10
_LOCATIONS_PREVIEW_CHARS = 512


def _clip(value: str, limit: int) -> str:
    return value if len(value) <= limit else value[:limit - 1] + "…"


def _decimal(value: object) -> Decimal | None:
    if value is None:
        return None
    try:
        amount = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError):
        return None
    return amount if amount.is_finite() else None


def _price_details(plan: dict) -> tuple[Decimal | None, object, bool]:
    periods = plan.get("periods")
    if isinstance(periods, list) and len(periods) > 1:
        candidates = [
            (amount, period)
            for period in periods
            if isinstance(period, dict)
            for amount in [_decimal(period.get("price"))]
            if amount is not None
        ]
        if candidates:
            amount, period = min(candidates, key=lambda item: item[0])
            return amount, period.get("discount_percent"), True
    return _decimal(plan.get("price")), plan.get("discount_percent"), False


def plan_catalog_price_label(plan: dict, t: dict) -> str:
    amount, discount_percent, is_starting_price = _price_details(plan)
    if amount is None:
        price = t["plan_catalog_price_unavailable"]
    else:
        value = f"{amount:.2f}"
        key = "plan_catalog_price_from" if is_starting_price else "plan_catalog_price"
        price = t[key].format(price=value)

    try:
        discount = int(discount_percent)
    except (TypeError, ValueError):
        discount = 0
    if 0 < discount <= 100:
        price += " · " + t["plan_catalog_discount"].format(percent=discount)
    return price


def _plain(value: object) -> str:
    return " ".join(str(value).split()) if value is not None else ""


def _device_limit(plan: dict, t: dict) -> str:
    current = _plain(plan.get("device_limit")) or _plain(plan.get("device_limit_default"))
    maximum = _plain(plan.get("device_limit_max"))
    if current and maximum:
        return t["plan_catalog_device_limit"].format(current=current, maximum=maximum)
    return current or t["plan_catalog_unavailable"]


def _locations(plan: dict, t: dict) -> str:
    categories = plan.get("location_categories")
    entries: list[tuple[str, str]] = []
    if "locations" in plan:
        locations = plan["locations"]
        if isinstance(locations, list):
            for location in locations:
                if not isinstance(location, dict):
                    continue
                name = _plain(location.get("name"))
                flag = _plain(location.get("flag_emoji"))
                if name:
                    entries.append(("", f"{flag} {name}" if flag else name))
    elif isinstance(categories, list):
        for category in categories:
            if not isinstance(category, dict):
                continue
            locations = category.get("locations")
            names = [
                name
                for location in locations if isinstance(location, dict)
                for name in [_plain(location.get("name"))]
                if name
            ] if isinstance(locations, list) else []
            if not names:
                continue
            category_name = _plain(category.get("name"))
            entries.extend((category_name, name) for name in names)
    if not entries:
        return t["plan_catalog_locations_empty"]
    preview = ""
    shown = 0
    previous_category = None
    for index, (category, name) in enumerate(entries):
        separator = ", " if category == previous_category else " · "
        entry = name if category == previous_category or not category else f"{category}: {name}"
        candidate = preview + (separator if preview else "") + entry
        remaining = len(entries) - index - 1
        suffix = " · " + t["plan_catalog_more_locations"].format(count=remaining) if remaining else ""
        if len(candidate + suffix) > _LOCATIONS_PREVIEW_CHARS:
            break
        preview = candidate
        shown += 1
        previous_category = category
    remaining = len(entries) - shown
    if remaining:
        suffix = t["plan_catalog_more_locations"].format(count=remaining)
        return f"{preview} · {suffix}" if preview else suffix
    return preview


def _traffic_reset(plan: dict, t: dict) -> str:
    mode = plan.get("traffic_reset_mode")
    key = {
        "global_monthly": "plan_catalog_reset_global",
        "billing_cycle_monthly": "plan_catalog_reset_billing_cycle",
    }.get(mode, "plan_catalog_reset_unavailable")
    return t[key]


def _paragraph(value: str) -> str:
    return "<p>" + value.replace("\n\n", "</p><p>").replace("\n", "<br>") + "</p>"


def _catalog_html(
    plans: list[dict], t: dict, header: str, notice: str = "",
) -> str:
    headers = (
        "plan_catalog_column_name",
        "plan_catalog_column_price",
        "plan_catalog_column_traffic",
        "plan_catalog_column_devices",
        "plan_catalog_column_locations",
    )
    rows: list[str] = []
    extra_lines: list[str] = []
    for plan in plans:
        name = _clip(_plain(plan_display_name(plan)) or t["plan_catalog_unavailable"], 96)
        cells = (
            f"<b>{html.escape(name)}</b>",
            html.escape(_clip(plan_catalog_price_label(plan, t), 128)),
            html.escape(_clip(plan_traffic_label(plan, t), 64)),
            html.escape(_clip(_device_limit(plan, t), 64)),
            html.escape(_locations(plan, t)),
        )
        rows.append("<tr>" + "".join(f"<td>{cell}</td>" for cell in cells) + "</tr>")
        extra_lines.append(
            t["plan_catalog_extra_line"].format(
                plan_name=html.escape(name),
                traffic_reset=html.escape(_traffic_reset(plan, t)),
            )
        )

    table_header = "<tr>" + "".join(
        f"<th>{html.escape(t[key])}</th>" for key in headers
    ) + "</tr>"
    table = f"<table bordered compact>{table_header}{''.join(rows)}</table>"
    extras = "".join(_paragraph(line) for line in extra_lines)
    return (_paragraph(notice) if notice else "") + _paragraph(header) + table + extras


def plan_catalog_pages(plans: list[dict], t: dict, header: str, notice: str = "") -> list[list[dict]]:
    pages: list[list[dict]] = []
    current: list[dict] = []
    for plan in plans:
        candidate = [*current, plan]
        body = _catalog_html(candidate, t, header, notice)
        if current and (
            len(candidate) > CATALOG_PAGE_PLANS
            or len(body.encode("utf-8")) > CATALOG_PAGE_BYTES - 256
        ):
            pages.append(current)
            current = [plan]
        else:
            current = candidate
    if current:
        pages.append(current)
    return pages


def plan_catalog_rich_message(
    plans: list[dict], t: dict, header: str, notice: str = "", *, page: int = 0, page_count: int = 1,
) -> InputRichMessage:
    body = _catalog_html(plans, t, header, notice)
    if page_count > 1:
        body += _paragraph(t["plan_catalog_page"].format(page=page + 1, total=page_count))
    if len(plans) > CATALOG_PAGE_PLANS or len(body.encode("utf-8")) > CATALOG_PAGE_BYTES:
        raise ValueError("Catalog must be split into bounded pages")
    return InputRichMessage(html=body, skip_entity_detection=True)
