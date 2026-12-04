from enum import Enum

from pydantic import BaseModel, Field


class UserRole(str, Enum):
    admin = "admin"
    manager = "manager"
    commercial = "commercial"
    comptable = "comptable"

class UsersBase(BaseModel):
    email: str
    

class UsersCreate(UsersBase):
    password: str = Field(min_length=8, max_length=256)

class UsersRead(UsersBase):
    id: int
    is_active: int
    role: UserRole
    manager_id: int | None = None

    class Config:
        from_attributes = True


class UserAdminCreate(UsersCreate):
    role: UserRole = UserRole.commercial
    is_active: bool = True
    manager_id: int | None = Field(default=None, gt=0)


class UserAdminUpdate(BaseModel):
    role: UserRole | None = None
    is_active: bool | None = None
    manager_id: int | None = Field(default=None, gt=0)


class UserPasswordReset(BaseModel):
    password: str = Field(min_length=8, max_length=256)


class OwnPasswordChange(BaseModel):
    current_password: str = Field(min_length=1, max_length=256)
    new_password: str = Field(min_length=8, max_length=256)


class ForgotPasswordRequest(BaseModel):
    email: str = Field(min_length=3, max_length=255)


class ForgotPasswordReset(BaseModel):
    token: str = Field(min_length=1)
    new_password: str = Field(min_length=8, max_length=256)
