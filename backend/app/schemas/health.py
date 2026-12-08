from typing import Literal

from pydantic import BaseModel


class HealthResponse(BaseModel):
    """Liveness payload: the process is up and serving requests."""

    status: Literal["ok"] = "ok"
