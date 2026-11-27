from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator


CategoryName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
LocationName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=128)]


class PlanLocationIn(BaseModel):
    id: int | None = Field(default=None, strict=True, gt=0)
    name: LocationName
    icon_source_url: str | None = Field(default=None, max_length=2048)


class PlanLocationCategoryIn(BaseModel):
    name: CategoryName
    locations: list[PlanLocationIn] = Field(max_length=512)


class PlanLocationsInput(BaseModel):
    location_categories: list[PlanLocationCategoryIn] = Field(default_factory=list, max_length=32)

    @model_validator(mode="after")
    def validate_location_count(self):
        if sum(len(category.locations) for category in self.location_categories) > 512:
            raise ValueError("A plan may contain at most 512 locations")
        return self


class PlanLocationRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    icon_revision: int | None = None


class PlanLocationCategoryRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    name: str
    locations: list[PlanLocationRead]


class AdminPlanLocationRead(PlanLocationRead):
    icon_source_url: str | None = None


class AdminPlanLocationCategoryRead(PlanLocationCategoryRead):
    locations: list[AdminPlanLocationRead]
