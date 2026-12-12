from typing import Literal

from pydantic import BaseModel, Field


class HealthResponse(BaseModel):
    """Liveness payload: the process is up and serving requests."""

    status: Literal["ok"] = Field(default="ok", examples=["ok"])
