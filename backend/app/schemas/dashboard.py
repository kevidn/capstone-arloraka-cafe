from datetime import date, datetime
from typing import Literal

from pydantic import BaseModel, Field


class DashboardKPIResponse(BaseModel):
    total_bottles: int = Field(..., description="Total botol terjual (status Approved)")
    total_revenue: int = Field(..., description="Total omzet (status Approved)")
    freelancer_commission: int = Field(
        ..., description="Total komisi freelancer 10% (status Approved)"
    )
    arloraka_revenue: int = Field(
        ..., description="Hak pendapatan Arloraka 90% (status Approved)"
    )
    reports_total: int = Field(..., description="Total seluruh laporan pada periode")
    approved_reports: int
    pending_reports: int
    rejected_reports: int
    revision_reports: int
    period_start: date | None = None
    period_end: date | None = None


class AnnualTrendItem(BaseModel):
    month: int = Field(..., ge=1, le=12)
    month_label: str
    sale_month: str = Field(..., description="Format YYYY-MM")
    approved_reports: int
    approved_bottles: int
    revenue: int
    commission: int
    management_share: int


class AnnualTrendResponse(BaseModel):
    year: int
    total_revenue: int
    total_bottles: int
    items: list[AnnualTrendItem]


class MonthlyTrendItem(BaseModel):
    date: str = Field(..., description="Format YYYY-MM-DD")
    day: int = Field(..., ge=1, le=31)
    approved_reports: int
    approved_bottles: int
    revenue: int
    commission: int
    management_share: int


class MonthlyTrendResponse(BaseModel):
    year: int
    month: int
    month_label: str
    total_revenue: int
    total_bottles: int
    items: list[MonthlyTrendItem]


class ProductPerformanceItem(BaseModel):
    product_id: int
    product_code: str | None = None
    product_name: str
    approved_reports: int
    bottles_sold: int
    revenue: int
    contribution_percent: float = Field(
        ..., description="Persentase kontribusi omzet terhadap total omzet"
    )


class ProductPerformanceResponse(BaseModel):
    total_bottles: int
    total_revenue: int
    items: list[ProductPerformanceItem]


class FreelancerPerformanceItem(BaseModel):
    freelancer_id: int
    freelancer_code: str | None = None
    freelancer_name: str
    approved_reports: int
    bottles_sold: int
    revenue: int
    commission: int
    management_share: int
    contribution_percent: float = Field(
        ..., description="Persentase kontribusi omzet terhadap total omzet"
    )


class FreelancerPerformanceResponse(BaseModel):
    total_bottles: int
    total_revenue: int
    total_commission: int
    items: list[FreelancerPerformanceItem]


class MonthlyCommissionRecapItem(BaseModel):
    sale_month: str = Field(..., description="Format YYYY-MM")
    approved_reports: int
    approved_bottles: int
    revenue: int
    commission: int
    recognition_status: str = Field(
        ...,
        description="'recognized' jika akhir bulan sudah lewat terhadap as_of_date, 'estimated' jika bulan berjalan/mendatang",
    )


class FreelancerDashboardResponse(BaseModel):
    freelancer_id: int
    freelancer_name: str
    freelancer_code: str | None = None
    as_of_date: date
    kpi: DashboardKPIResponse
    recognized_commission_total: int = Field(
        ..., description="Total komisi yang sudah diakui akhir bulan"
    )
    estimated_commission_total: int = Field(
        ..., description="Estimasi komisi bulan berjalan (belum akhir bulan)"
    )
    monthly_commission_recap: list[MonthlyCommissionRecapItem]
    top_products: list[ProductPerformanceItem]


class FreelancerMonthlyCommissionItem(BaseModel):
    freelancer_id: int
    freelancer_code: str | None = None
    freelancer_name: str
    approved_reports: int
    approved_bottles: int
    revenue: int
    commission: int
    management_share: int


class ManagementMonthlyCommissionResponse(BaseModel):
    year: int
    month: int
    sale_month: str
    month_end_date: date
    as_of_date: date
    recognition_status: str = Field(
        ...,
        description="'recognized' jika as_of_date >= akhir bulan, 'estimated' jika belum akhir bulan (dibedakan dari pencairan)",
    )
    total_bottles: int
    total_revenue: int
    total_commission: int
    total_management_share: int
    items: list[FreelancerMonthlyCommissionItem]


class DashboardSummaryResponse(BaseModel):
    period_label: str = Field(..., description="Label periode yang diringkas")
    summary: str = Field(..., description="Narasi ringkas performa penjualan")
    highlights: list[str] = Field(
        default_factory=list,
        description="Poin-poin penting singkat yang bisa ditampilkan sebagai bullet",
    )
    source: Literal["llm", "template"] = Field(
        ...,
        description="'llm' jika dihasilkan model generatif, 'template' jika memakai fallback",
    )
    model: str | None = Field(None, description="Nama model generatif yang dipakai, jika ada")
    generated_at: datetime
