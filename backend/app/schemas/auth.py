from pydantic import AfterValidator, BaseModel, EmailStr, Field
from typing import Annotated

from app.schemas.common import ORMModel


COMMON = {"password", "password1", "password123", "12345678", "123456789", "qwertyui", "qwerty123", "iloveyou", "admin123", "welcome1", "letmein1"}


def strong_password(value: str) -> str:
    """At least 8 characters with a letter and a digit, and not one of the passwords everybody tries first."""
    if not any(ch.isalpha() for ch in value) or not any(ch.isdigit() for ch in value):
        raise ValueError("must contain at least one letter and one number")
    if value.lower() in COMMON or len(set(value)) < 4:
        raise ValueError("is too easy to guess")
    return value


NewPassword = Annotated[str, Field(min_length=8, max_length=200), AfterValidator(strong_password)]


class LoginRequest(BaseModel):
    # Plain string on purpose: sign-in must accept whatever address the account was created with.
    email: str = Field(min_length=3, max_length=190)
    password: str = Field(min_length=1, max_length=200)
    remember: bool = False


class RefreshRequest(BaseModel):
    remember: bool = False  # the sign-in used "Remember me": the new token lasts as long


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"


class LoginResponse(BaseModel):
    """A sign-in answer: the token, or (when the login uses two-factor) the next step. `mfa_token` is only good for the two-factor calls, never for the app."""

    access_token: str = ""
    token_type: str = "bearer"
    mfa_required: bool = False  # the password was right; ask for the 6-digit code
    mfa_setup_required: bool = False  # this login must set two-factor up before it gets in
    mfa_token: str = ""


class TwoFactorCode(BaseModel):
    mfa_token: str = ""  # the token from the sign-in; not needed when already signed in
    code: str = Field(min_length=6, max_length=20)
    remember: bool = False


class TwoFactorSetupRequest(BaseModel):
    mfa_token: str = ""


class TwoFactorDisable(BaseModel):
    password: str = Field(min_length=1, max_length=200)
    code: str = Field(min_length=6, max_length=20)


class LoginResponse(BaseModel):
    """A sign-in answer: the token, or (when the login uses two-factor) the next step. `mfa_token` is only good for the two-factor calls, never for the app."""

    access_token: str = ""
    token_type: str = "bearer"
    mfa_required: bool = False  # the password was right; ask for the 6-digit code
    mfa_setup_required: bool = False  # this login must set two-factor up before it gets in
    mfa_token: str = ""


class TwoFactorCode(BaseModel):
    mfa_token: str = ""  # the token from the sign-in; not needed when already signed in
    code: str = Field(min_length=6, max_length=20)
    remember: bool = False


class TwoFactorSetupRequest(BaseModel):
    mfa_token: str = ""


class TwoFactorDisable(BaseModel):
    password: str = Field(min_length=1, max_length=200)
    code: str = Field(min_length=6, max_length=20)


class UserOut(ORMModel):
    id: int
    email: str
    full_name: str
    role: str
    is_active: bool
    employee_id: int | None = None


class MeOut(UserOut):
    """The signed-in user, with what their role may do (["*"] for everything) so the app can hide what is not theirs."""

    permissions: list[str] = []
    two_factor: bool = False  # two-factor sign-in is on for this login
    two_factor_required: bool = False  # this login's role must use it
    all_entities: bool = True  # not limited to some entities (Employee > Employee Role); deleting an employee needs it


class UserCreate(BaseModel):
    email: EmailStr
    full_name: str = Field(min_length=2, max_length=160)
    password: NewPassword
    role: str = "employee"
    employee_id: int | None = None


class UserUpdate(BaseModel):
    full_name: str | None = Field(default=None, min_length=2, max_length=160)
    role: str | None = None
    is_active: bool | None = None


class ResetPassword(BaseModel):
    new_password: NewPassword


class ChangePassword(BaseModel):
    current_password: str
    new_password: NewPassword


class ForgotPassword(BaseModel):
    email: str = Field(min_length=3, max_length=254)
    origin: str = Field(default="", max_length=200)  # the address of this application, so the link in the email opens it


class SetupPassword(BaseModel):
    token: str = Field(min_length=20, max_length=2000)
    new_password: NewPassword
