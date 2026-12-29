from datetime import datetime, timezone

from sqlmodel import Field, SQLModel


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class User(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    username: str = Field(index=True, unique=True, min_length=3, max_length=50)
    hashed_password: str
    created_at: datetime = Field(default_factory=_utc_now)


class PrintJob(SQLModel, table=True):
    id: int | None = Field(default=None, primary_key=True)
    owner_id: int = Field(foreign_key="user.id", index=True)
    filename: str = Field(max_length=255)
    mode: str = Field(max_length=32)
    status: str = Field(max_length=32)
    original_size: str = Field(max_length=32)
    output_size: str = Field(max_length=32)
    target_dpi: int
    recommended_max_width_in: float
    recommended_max_height_in: float
    transparent_pct: float
    created_at: datetime = Field(default_factory=_utc_now)


class UserCreate(SQLModel):
    username: str = Field(min_length=3, max_length=50)
    password: str = Field(min_length=8, max_length=128)


class UserPublic(SQLModel):
    id: int
    username: str
    created_at: datetime


class TokenResponse(SQLModel):
    access_token: str
    token_type: str = "bearer"