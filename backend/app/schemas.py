from typing import Any, Literal

from pydantic import BaseModel, Field


class SearchJobCreate(BaseModel):
    name: str = Field(min_length=2, max_length=72)
    alias: str = Field(default="", max_length=300)
    fresh: bool = True
    literal: bool = False


class SearchJobAccepted(BaseModel):
    id: str
    status: Literal["queued"]
    poll_url: str


class SearchJobStatus(BaseModel):
    id: str
    name: str
    status: Literal["queued", "running", "completed", "failed"]
    progress: int = Field(ge=0, le=100)
    error: str | None = None
    report: dict[str, Any] | None = None
