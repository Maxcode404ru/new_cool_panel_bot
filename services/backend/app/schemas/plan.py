from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.plan_location import (
    PlanLocationCategoryRead,
    PlanLocationGroupRead,
    PlanLocationRead,
)

PlanTrafficResetMode = Literal["global_monthly", "billing_cycle_monthly"]
PLAN_TRAFFIC_RESET_MODES = ("global_monthly", "billing_cycle_monthly")


class PlanPeriodRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    duration_days: int
    price: Decimal
    discount_percent: int | None = None


class PlanRead(BaseModel):
    model_config = ConfigDict(from_attributes=True, populate_by_name=True)

    id: int
    name: str
    display_name: str | None = None
    short_name: str | None
    description: str | None
    price: Decimal
    duration_days: int
    traffic_limit_bytes: int | None
    device_limit: int = Field(validation_alias="device_limit_default")
    device_limit_max: int | None
    sort_order: int
    plan_type: str
    is_public: bool
    locations: list[PlanLocationRead] = Field(default_factory=list)
    location_categories: list[PlanLocationCategoryRead] = Field(default_factory=list)
    location_groups: list[PlanLocationGroupRead] = Field(default_factory=list)
    icon_revision: int | None = None
    traffic_reset_mode: PlanTrafficResetMode | None = None
    periods: list[PlanPeriodRead] = []
    discount_percent: int | None = None

    @field_validator("traffic_reset_mode", mode="before")
    @classmethod
    def _known_traffic_reset_mode(cls, value: object) -> object:
        return value if value in PLAN_TRAFFIC_RESET_MODES else None
