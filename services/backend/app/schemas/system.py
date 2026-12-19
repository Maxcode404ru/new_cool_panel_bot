from pydantic import BaseModel


class SystemStatus(BaseModel):
    remnawave_online: bool
    remnawave_version: str | None = None


class OkResponse(BaseModel):
    ok: bool = True
