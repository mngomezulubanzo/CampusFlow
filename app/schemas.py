import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, field_validator

from app.timeutil import to_naive_utc


class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=10, max_length=128)
    full_name: str = Field(min_length=1, max_length=120)
    role: Literal["student", "lecturer"]

    @field_validator("password")
    @classmethod
    def password_strength(cls, value: str) -> str:
        if not re.search(r"[A-Za-z]", value) or not re.search(r"\d", value):
            raise ValueError("Password must contain at least one letter and one digit")
        return value

    @field_validator("email")
    @classmethod
    def lower_email(cls, value: str) -> str:
        return value.lower()


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(max_length=128)

    @field_validator("email")
    @classmethod
    def lower_email(cls, value: str) -> str:
        return value.lower()


class RefreshIn(BaseModel):
    refresh_token: str = Field(min_length=10, max_length=200)


class TokenOut(BaseModel):
    access_token: str
    refresh_token: str
    token_type: str = "bearer"


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    full_name: str
    role: str


class ModuleIn(BaseModel):
    code: str = Field(min_length=2, max_length=20, pattern=r"^[A-Za-z0-9]+$")
    name: str = Field(min_length=1, max_length=160)

    @field_validator("code")
    @classmethod
    def upper_code(cls, value: str) -> str:
        return value.upper()


class ModuleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str
    lecturer_id: int


class CatalogueOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    code: str
    name: str


class AssessmentIn(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    due_date: datetime
    weight: float = Field(gt=0, le=100)
    max_mark: float = Field(gt=0, le=10000)

    @field_validator("due_date")
    @classmethod
    def normalise_due(cls, value: datetime) -> datetime:
        return to_naive_utc(value)


class AssessmentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    module_id: int
    title: str
    due_date: datetime
    weight: float
    max_mark: float


class MarkIn(BaseModel):
    mark: float = Field(ge=0, le=10000)


class GradeOut(BaseModel):
    assessment_id: int
    student_id: int
    mark: float


class AnnouncementIn(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    body: str = Field(min_length=1, max_length=5000)


class AnnouncementOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    module_id: int
    title: str
    body: str
    created_at: datetime


class NotificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    kind: str
    message: str
    is_read: bool
    created_at: datetime


class DocumentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    module_id: int | None
    title: str
    original_filename: str
    kind: str
    size_bytes: int
    status: str
    error: str | None
    chunk_count: int
    created_at: datetime


class CitationOut(BaseModel):
    index: int
    document_id: int
    document_title: str
    label: str
    snippet: str


class AskIn(BaseModel):
    question: str = Field(min_length=3, max_length=500)
    document_ids: list[int] | None = Field(default=None, max_length=20)
    module_id: int | None = None


class AskOut(BaseModel):
    supported: bool
    answer: str | None
    message: str | None
    citations: list[CitationOut]


class DocIdIn(BaseModel):
    document_id: int


class QuizIn(BaseModel):
    document_id: int
    count: int = Field(default=5, ge=1, le=10)


class FlashIn(BaseModel):
    document_id: int
    count: int = Field(default=10, ge=1, le=20)


class ExplainIn(BaseModel):
    concept: str = Field(min_length=2, max_length=200)
    document_ids: list[int] | None = Field(default=None, max_length=20)
    module_id: int | None = None


class TextOut(BaseModel):
    document_id: int
    text: str


class QuizQuestion(BaseModel):
    question: str = Field(min_length=3, max_length=600)
    options: list[str] = Field(min_length=2, max_length=4)
    answer_index: int = Field(ge=0)
    explanation: str = Field(default="", max_length=600)

    @field_validator("answer_index")
    @classmethod
    def index_in_range(cls, value: int, info) -> int:
        options = info.data.get("options")
        if options is not None and value >= len(options):
            raise ValueError("answer_index is outside the options")
        return value


class QuizOut(BaseModel):
    questions: list[QuizQuestion]


class FlashCard(BaseModel):
    front: str = Field(min_length=1, max_length=300)
    back: str = Field(min_length=1, max_length=800)


class FlashOut(BaseModel):
    cards: list[FlashCard]
