from pydantic import BaseModel


class AdminOkResponse(BaseModel):
    ok: bool = True
