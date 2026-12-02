from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class SalesTargetUpsert(BaseModel):
    year: int = Field(..., ge=2000, le=2100)
    month: int = Field(..., ge=1, le=12)
    freelancer_id: int | None = Field(
        None,
        description="ID freelancer (kosongkan/null untuk target global Arloraka Coffee)",
    )
    target_bottles: int = Field(..., gt=0, description="Target jumlah botol terjual")
    target_revenue: int | None = Field(
        None, gt=0, description="Target omzet opsional dalam Rupiah"
    )


class SalesTargetResponse(BaseModel):
    id: int
    year: int
    month: int
    sale_month: str
    freelancer_id: int | None = None
    freelancer_name: str | None = None
    target_bottles: int
    target_revenue: int | None = None
    actual_bottles: int = 0
    actual_revenue: int = 0
    achievement_percent: float = 0.0
    target_status: str = "configured"
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)
