import uuid

from pydantic import BaseModel, ConfigDict, Field

# Loose length caps only: exact username/email/password rules live in services/auth.py so they
# come back as snake_case codes the web app can translate.


class SignupIn(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    first_name: str = Field(min_length=1, max_length=60)
    last_name: str = Field(min_length=1, max_length=60)
    username: str = Field(max_length=64)
    email: str = Field(max_length=320)
    password: str = Field(max_length=256)


class LoginIn(BaseModel):
    login: str = Field(max_length=320)  # username or email
    password: str = Field(max_length=256)


class LogoutIn(BaseModel):
    push_endpoint: str | None = Field(default=None, max_length=1000)


class TokenIn(BaseModel):
    token: str = Field(max_length=128)


class ForgotIn(BaseModel):
    email: str = Field(max_length=320)


class ResetIn(BaseModel):
    token: str = Field(max_length=128)
    password: str = Field(max_length=256)


class ChangePasswordIn(BaseModel):
    current_password: str = Field(max_length=256)
    new_password: str = Field(max_length=256)


class PhoneIn(BaseModel):
    phone: str = Field(max_length=32)


class CodeIn(BaseModel):
    code: str = Field(min_length=6, max_length=6)


class AdminFlagIn(BaseModel):
    is_admin: bool


class UserOut(BaseModel):
    id: uuid.UUID
    first_name: str
    last_name: str
    username: str
    email: str
    email_verified: bool
    phone: str | None
    phone_verified: bool
    locale: str


class TokenOut(BaseModel):
    access_token: str
    user: UserOut
