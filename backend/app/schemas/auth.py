import uuid
from datetime import datetime

from pydantic import BaseModel, EmailStr, Field

from app.models.enums import ScriptPref
from app.schemas.common import ApiModel


class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=8, max_length=256)


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class RefreshIn(BaseModel):
    refresh_token: str | None = None


class TokenOut(BaseModel):
    access_token: str
    token_type: str = "bearer"  # noqa: S105
    expires_in: int
    refresh_token: str


class UserOut(ApiModel):
    id: uuid.UUID
    email: str
    script_pref: ScriptPref
    created_at: datetime


class UserPatch(BaseModel):
    script_pref: ScriptPref | None = None
