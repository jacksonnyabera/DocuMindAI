from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class DocumentResponse(BaseModel):
    """Safe document metadata returned to an organization member."""

    model_config = ConfigDict(from_attributes=True)

    id: UUID
    filename: str
    file_type: str
    status: str
    total_pages: int
    total_chunks: int
    created_at: datetime
    updated_at: datetime

    job_status: str | None = None
    job_attempts: int | None = None
    job_max_attempts: int | None = None
    processing_duration_ms: int | None = None
    job_finished_at: datetime | None = None
