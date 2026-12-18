from datetime import datetime
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, PositiveInt, StringConstraints, field_validator

from app.services.flags import is_valid_flag_code, normalize_flag_code

LocationName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]
SquadId = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]


class FlagRead(BaseModel):
    code: str
    name: str


class SquadLocationCreate(BaseModel):
    squad_id: SquadId
    name: LocationName
    country_code: str = Field(min_length=2, max_length=8)
    sort_order: int | None = Field(default=None, ge=0, le=2_147_483_647)

    @field_validator("country_code", mode="before")
    @classmethod
    def normalize_country_code(cls, value: object) -> object:
        if isinstance(value, str):
            value = normalize_flag_code(value)
            if not is_valid_flag_code(value):
                raise ValueError("country_code must be an ISO 3166 country or region code")
        return value


class SquadLocationUpdate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    squad_id: SquadId | None = None
    name: LocationName | None = None
    country_code: str | None = Field(default=None, min_length=2, max_length=8)
    sort_order: int | None = Field(default=None, ge=0, le=2_147_483_647)

    @field_validator("country_code", mode="before")
    @classmethod
    def normalize_country_code(cls, value: object) -> object:
        if isinstance(value, str):
            value = normalize_flag_code(value)
            if not is_valid_flag_code(value):
                raise ValueError("country_code must be an ISO 3166 country or region code")
        return value


class SquadLocationRead(BaseModel):
    id: int
    squad_id: str
    name: str
    country_code: str
    flag_url: str
    flag_emoji: str
    sort_order: int
    created_at: datetime
    updated_at: datetime


class PlanLocationRead(BaseModel):
    id: int
    name: str
    country_code: str
    flag_url: str
    flag_emoji: str


class PlanLocationGroupRead(BaseModel):
    squad_id: str
    name: str
    locations: list[PlanLocationRead]


class SquadOrderUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    expected_squad_ids: list[SquadId] = Field(default_factory=list, max_length=4096)
    squad_ids: list[SquadId] = Field(default_factory=list, max_length=4096)


class SquadLocationOrderUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    squad_id: SquadId
    expected_location_ids: list[PositiveInt] = Field(default_factory=list, max_length=4096)
    location_ids: list[PositiveInt] = Field(default_factory=list, max_length=4096)


class LegacyPlanLocationRead(BaseModel):
    id: int
    name: str
    icon_revision: int | None = None


class PlanLocationCategoryRead(BaseModel):
    name: str
    locations: list[LegacyPlanLocationRead]
