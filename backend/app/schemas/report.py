from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, computed_field

from app.models.report import ReportStatus
from app.schemas.product import ProductResponse
from app.schemas.user import UserResponse


class ReportItemBase(BaseModel):
    product_id: int
    quantity: int = Field(..., gt=0, description="Jumlah botol yang terjual")


class ReportItemCreate(ReportItemBase):
    pass


class ReportItemResponse(ReportItemBase):
    id: int
    unit_price: int
    subtotal: int
    product: ProductResponse | None = None

    model_config = ConfigDict(from_attributes=True)


class ProofResponse(BaseModel):
    id: int
    file_name: str
    file_path: str
    content_type: str
    file_size: int
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ReportHistoryResponse(BaseModel):
    id: int
    actor_id: int
    actor: UserResponse | None = None
    action: str
    from_status: str | None = None
    to_status: str
    notes: str | None = None
    created_at: datetime

    model_config = ConfigDict(from_attributes=True)


class ReportCreate(BaseModel):
    report_date: datetime | None = None
    payment_method: str | None = Field(
        None, description="Metode pembayaran (Cash, QRIS, Transfer)"
    )
    sale_location: str | None = Field(None, description="Lokasi penjualan")
    notes: str | None = Field(None, description="Catatan tambahan laporan")
    items: list[ReportItemCreate] = Field(..., min_length=1)


class ReportRevisionUpdate(BaseModel):
    payment_method: str | None = Field(
        None, description="Metode pembayaran (Cash, QRIS, Transfer)"
    )
    sale_location: str | None = Field(None, description="Lokasi penjualan")
    notes: str | None = Field(None, description="Catatan tambahan laporan")
    items: list[ReportItemCreate] = Field(..., min_length=1)


class ReportVerifyRequest(BaseModel):
    status: ReportStatus = Field(
        ...,
        description="Keputusan verifikasi: 'approved', 'rejected', atau 'revision'",
    )
    revision_notes: str | None = Field(
        None,
        description="Wajib diisi jika status rejected atau revision",
    )


class AnomalyReasonSchema(BaseModel):
    code: str
    message: str


class ReportResponse(BaseModel):
    id: int
    freelancer_id: int
    freelancer: UserResponse | None = None
    report_date: datetime
    source_transaction_id: str | None = None
    payment_method: str | None = None
    sale_location: str | None = None
    notes: str | None = None
    status: ReportStatus
    revision_notes: str | None = None
    total_bottles: int
    total_omzet: int
    commission_amount: int
    management_share: int
    is_flagged_anomaly: bool
    anomaly_reasons: list[AnomalyReasonSchema] | None = None
    scoring_status: str | None = None
    model_version: str | None = None
    model_score: float | None = None
    model_threshold: float | None = None
    items: list[ReportItemResponse] = []
    proofs: list[ProofResponse] = []
    histories: list[ReportHistoryResponse] = []
    created_at: datetime
    updated_at: datetime

    model_config = ConfigDict(from_attributes=True)

    @computed_field
    @property
    def anomaly_reason(self) -> str | None:
        """Backward-compatible single-string reason for older frontend clients."""
        if not self.anomaly_reasons:
            return None
        return "; ".join(reason.message for reason in self.anomaly_reasons)


class PaginatedReportResponse(BaseModel):
    items: list[ReportResponse]
    total: int = Field(..., description="Total data sesuai filter")
    page: int = Field(..., description="Halaman saat ini (mulai dari 1)")
    page_size: int = Field(..., description="Jumlah data per halaman")
    total_pages: int = Field(..., description="Total jumlah halaman")
