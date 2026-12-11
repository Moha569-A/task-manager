"""
Pydantic schemas — request/response contracts for the API.

These double as the OpenAPI documentation you see at /docs.
"""
from datetime import UTC, date, datetime
from enum import Enum

from pydantic import BaseModel, ConfigDict, Field, field_serializer, field_validator


def _utc_iso(value: datetime | None) -> str | None:
    """Serialize datetimes with an explicit UTC offset.

    SQLite's DateTime storage silently drops tzinfo (values are written as
    UTC), so without this the JSON carries no offset and browsers parse
    timestamps as *local* time — date chips could show the wrong day (L4).
    On PostgreSQL the values already come back tz-aware; this normalizes both.
    """
    if value is None:
        return None
    if value.tzinfo is None:
        value = value.replace(tzinfo=UTC)
    return value.isoformat()

# ---------------------------------------------------------------- enums

class TaskStatus(str, Enum):
    pending = "pending"
    in_progress = "in_progress"
    completed = "completed"


class TaskPriority(str, Enum):
    low = "low"
    medium = "medium"
    high = "high"
    urgent = "urgent"


# ---------------------------------------------------------------- auth

class UserCreate(BaseModel):
    full_name: str = Field(min_length=2, max_length=120, examples=["Ada Lovelace"])
    email: str = Field(
        pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$",
        examples=["ada@example.com"],
    )
    password: str = Field(min_length=8, max_length=128)

    @field_validator("full_name")
    @classmethod
    def strip_name(cls, v: str) -> str:
        # min_length runs pre-strip: " a " (3 chars) used to store as "a"
        # while PATCH-style blank checks rejected the equivalent elsewhere (I3).
        v = v.strip()
        if len(v) < 2:
            raise ValueError("Full name must be at least 2 characters")
        return v


class UserLogin(BaseModel):
    email: str
    password: str


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    full_name: str
    created_at: datetime

    @field_serializer("created_at", when_used="json")
    def _ser_created(self, v: datetime) -> str:
        return _utc_iso(v)  # type: ignore[return-value]


class AuthResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    user: UserOut


# ---------------------------------------------------------------- tasks

class TaskCreate(BaseModel):
    title: str = Field(min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    status: TaskStatus = TaskStatus.pending
    priority: TaskPriority = TaskPriority.medium
    due_date: date | None = None

    @field_validator("title")
    @classmethod
    def strip_title(cls, v: str) -> str:
        # min_length=1 passes "   " — re-validate after stripping so create
        # and update reject blank titles identically (L1).
        v = v.strip()
        if not v:
            raise ValueError("Title cannot be empty")
        return v


class TaskUpdate(BaseModel):
    """PATCH semantics: omitted fields stay unchanged, explicit null clears."""

    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    status: TaskStatus | None = None
    priority: TaskPriority | None = None
    due_date: date | None = None

    @field_validator("title")
    @classmethod
    def strip_title(cls, v: str | None) -> str | None:
        if v is None:
            return v
        v = v.strip()
        if not v:
            raise ValueError("Title cannot be empty")
        return v


class TaskOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    user_id: int
    title: str
    description: str | None
    status: TaskStatus
    priority: TaskPriority
    due_date: date | None
    completed_at: datetime | None
    created_at: datetime
    updated_at: datetime

    @field_serializer("created_at", "updated_at", "completed_at", when_used="json")
    def _ser_datetimes(self, v: datetime | None) -> str | None:
        return _utc_iso(v)


# ---------------------------------------------------------------- dashboard

class DayCount(BaseModel):
    date: date
    count: int


class DashboardSummary(BaseModel):
    total_tasks: int
    completed: int
    in_progress: int
    pending: int
    overdue: int
    due_today: int
    completion_rate: float
    by_priority: dict[str, int]
    completed_last_7_days: list[DayCount]
    recent_tasks: list[TaskOut]
