import calendar
from datetime import UTC, date, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    get_current_user,
    get_db,
    require_freelancer,
    require_management,
)
from app.models.product import Product
from app.models.report import Report, ReportItem, ReportStatus
from app.models.user import User, UserRole
from app.schemas.dashboard import (
    AnnualTrendItem,
    AnnualTrendResponse,
    DashboardKPIResponse,
    DashboardSummaryResponse,
    FreelancerDashboardResponse,
    FreelancerMonthlyCommissionItem,
    FreelancerPerformanceItem,
    FreelancerPerformanceResponse,
    ManagementMonthlyCommissionResponse,
    MonthlyCommissionRecapItem,
    MonthlyTrendItem,
    MonthlyTrendResponse,
    ProductPerformanceItem,
    ProductPerformanceResponse,
)
from app.services.generative import build_context, generate_summary, now_utc

router = APIRouter(prefix="/dashboard", tags=["dashboard"])

MONTH_NAMES_ID = [
    "",
    "Januari",
    "Februari",
    "Maret",
    "April",
    "Mei",
    "Juni",
    "Juli",
    "Agustus",
    "September",
    "Oktober",
    "November",
    "Desember",
]


def _resolve_date_range(
    year: int | None,
    month: int | None,
    start_date: date | None,
    end_date: date | None,
) -> tuple[datetime | None, datetime | None, date | None, date | None]:
    """Resolve global date filter parameters into UTC datetime bounds [start, end)."""
    if month is not None and year is None and start_date is None and end_date is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Parameter 'year' wajib diisi jika menggunakan filter 'month'.",
        )

    if start_date is not None or end_date is not None:
        if start_date is not None and end_date is not None and start_date > end_date:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="'start_date' tidak boleh lebih besar dari 'end_date'.",
            )
        start_dt = (
            datetime(start_date.year, start_date.month, start_date.day, tzinfo=UTC)
            if start_date
            else None
        )
        end_dt = (
            datetime(end_date.year, end_date.month, end_date.day, tzinfo=UTC)
            + timedelta(days=1)
            if end_date
            else None
        )
        return start_dt, end_dt, start_date, end_date

    if year is not None:
        if month is not None:
            last_day = calendar.monthrange(year, month)[1]
            p_start = date(year, month, 1)
            p_end = date(year, month, last_day)
            start_dt = datetime(year, month, 1, tzinfo=UTC)
            end_dt = datetime(year, month, last_day, tzinfo=UTC) + timedelta(days=1)
            return start_dt, end_dt, p_start, p_end
        p_start = date(year, 1, 1)
        p_end = date(year, 12, 31)
        start_dt = datetime(year, 1, 1, tzinfo=UTC)
        end_dt = datetime(year + 1, 1, 1, tzinfo=UTC)
        return start_dt, end_dt, p_start, p_end

    return None, None, None, None


def _build_report_conditions(
    current_user: User,
    freelancer_id: int | None,
    start_dt: datetime | None,
    end_dt: datetime | None,
    approved_only: bool = False,
) -> list:
    conditions = []
    if current_user.role == UserRole.FREELANCER:
        conditions.append(Report.freelancer_id == current_user.id)
    elif freelancer_id is not None:
        conditions.append(Report.freelancer_id == freelancer_id)

    if start_dt is not None:
        conditions.append(Report.report_date >= start_dt)
    if end_dt is not None:
        conditions.append(Report.report_date < end_dt)
    if approved_only:
        conditions.append(Report.status == ReportStatus.APPROVED)

    return conditions


@router.get("/kpi", response_model=DashboardKPIResponse)
async def get_dashboard_kpi(
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
    year: int | None = Query(None, ge=2000, le=2100, description="Filter tahun"),
    month: int | None = Query(None, ge=1, le=12, description="Filter bulan (1-12)"),
    start_date: date | None = Query(None, description="Tanggal awal (YYYY-MM-DD)"),
    end_date: date | None = Query(None, description="Tanggal akhir (YYYY-MM-DD)"),
    freelancer_id: int | None = Query(
        None, description="Filter ID freelancer (Khusus Manajemen)"
    ),
) -> DashboardKPIResponse:
    """KPI Cards utama dashboard.

    Hanya laporan berstatus Approved yang dihitung ke total botol, omzet, komisi 10%,
    dan pendapatan Arloraka 90%. Freelancer otomatis hanya melihat datanya sendiri.
    """
    start_dt, end_dt, p_start, p_end = _resolve_date_range(
        year, month, start_date, end_date
    )
    conditions = _build_report_conditions(
        current_user, freelancer_id, start_dt, end_dt, approved_only=False
    )

    query = select(
        Report.status,
        Report.total_bottles,
        Report.total_omzet,
        Report.commission_amount,
        Report.management_share,
    )
    if conditions:
        query = query.where(*conditions)

    rows = (await db.execute(query)).all()

    total_bottles = 0
    total_revenue = 0
    freelancer_commission = 0
    arloraka_revenue = 0
    counts = {
        ReportStatus.APPROVED: 0,
        ReportStatus.PENDING: 0,
        ReportStatus.REJECTED: 0,
        ReportStatus.REVISION: 0,
    }

    for status_val, bottles, omzet, commission, mgmt_share in rows:
        counts[status_val] = counts.get(status_val, 0) + 1
        if status_val == ReportStatus.APPROVED:
            total_bottles += bottles
            total_revenue += omzet
            freelancer_commission += commission
            arloraka_revenue += mgmt_share

    return DashboardKPIResponse(
        total_bottles=total_bottles,
        total_revenue=total_revenue,
        freelancer_commission=freelancer_commission,
        arloraka_revenue=arloraka_revenue,
        reports_total=len(rows),
        approved_reports=counts[ReportStatus.APPROVED],
        pending_reports=counts[ReportStatus.PENDING],
        rejected_reports=counts[ReportStatus.REJECTED],
        revision_reports=counts[ReportStatus.REVISION],
        period_start=p_start,
        period_end=p_end,
    )


@router.get("/sales-trend/annual", response_model=AnnualTrendResponse)
async def get_annual_sales_trend(
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
    year: int = Query(2026, ge=2000, le=2100, description="Tahun analisis"),
    freelancer_id: int | None = Query(
        None, description="Filter ID freelancer (Khusus Manajemen)"
    ),
) -> AnnualTrendResponse:
    """Annual Revenue Trend (12 bulan Januari-Desember).

    Bulan tanpa transaksi Approved tetap ditampilkan dengan nilai 0.
    """
    start_dt = datetime(year, 1, 1, tzinfo=UTC)
    end_dt = datetime(year + 1, 1, 1, tzinfo=UTC)
    conditions = _build_report_conditions(
        current_user, freelancer_id, start_dt, end_dt, approved_only=True
    )

    query = select(
        Report.report_date,
        Report.total_bottles,
        Report.total_omzet,
        Report.commission_amount,
        Report.management_share,
    ).where(*conditions)

    rows = (await db.execute(query)).all()

    buckets = {
        m: {
            "reports": 0,
            "bottles": 0,
            "revenue": 0,
            "commission": 0,
            "management_share": 0,
        }
        for m in range(1, 13)
    }

    for r_date, bottles, omzet, commission, mgmt_share in rows:
        m = r_date.month
        buckets[m]["reports"] += 1
        buckets[m]["bottles"] += bottles
        buckets[m]["revenue"] += omzet
        buckets[m]["commission"] += commission
        buckets[m]["management_share"] += mgmt_share

    items = [
        AnnualTrendItem(
            month=m,
            month_label=MONTH_NAMES_ID[m],
            sale_month=f"{year:04d}-{m:02d}",
            approved_reports=buckets[m]["reports"],
            approved_bottles=buckets[m]["bottles"],
            revenue=buckets[m]["revenue"],
            commission=buckets[m]["commission"],
            management_share=buckets[m]["management_share"],
        )
        for m in range(1, 13)
    ]

    return AnnualTrendResponse(
        year=year,
        total_revenue=sum(i.revenue for i in items),
        total_bottles=sum(i.approved_bottles for i in items),
        items=items,
    )


@router.get("/sales-trend/monthly", response_model=MonthlyTrendResponse)
async def get_monthly_sales_trend(
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
    year: int = Query(2026, ge=2000, le=2100, description="Tahun analisis"),
    month: int = Query(..., ge=1, le=12, description="Bulan analisis (1-12)"),
    freelancer_id: int | None = Query(
        None, description="Filter ID freelancer (Khusus Manajemen)"
    ),
) -> MonthlyTrendResponse:
    """Monthly Revenue Detail (harian tanggal 1 s/d akhir bulan).

    Tanggal tanpa transaksi Approved tetap ditampilkan dengan nilai 0.
    """
    days_in_month = calendar.monthrange(year, month)[1]
    start_dt = datetime(year, month, 1, tzinfo=UTC)
    end_dt = datetime(year, month, days_in_month, tzinfo=UTC) + timedelta(days=1)
    conditions = _build_report_conditions(
        current_user, freelancer_id, start_dt, end_dt, approved_only=True
    )

    query = select(
        Report.report_date,
        Report.total_bottles,
        Report.total_omzet,
        Report.commission_amount,
        Report.management_share,
    ).where(*conditions)

    rows = (await db.execute(query)).all()

    buckets = {
        d: {
            "reports": 0,
            "bottles": 0,
            "revenue": 0,
            "commission": 0,
            "management_share": 0,
        }
        for d in range(1, days_in_month + 1)
    }

    for r_date, bottles, omzet, commission, mgmt_share in rows:
        d = r_date.day
        buckets[d]["reports"] += 1
        buckets[d]["bottles"] += bottles
        buckets[d]["revenue"] += omzet
        buckets[d]["commission"] += commission
        buckets[d]["management_share"] += mgmt_share

    items = [
        MonthlyTrendItem(
            date=f"{year:04d}-{month:02d}-{d:02d}",
            day=d,
            approved_reports=buckets[d]["reports"],
            approved_bottles=buckets[d]["bottles"],
            revenue=buckets[d]["revenue"],
            commission=buckets[d]["commission"],
            management_share=buckets[d]["management_share"],
        )
        for d in range(1, days_in_month + 1)
    ]

    return MonthlyTrendResponse(
        year=year,
        month=month,
        month_label=MONTH_NAMES_ID[month],
        total_revenue=sum(i.revenue for i in items),
        total_bottles=sum(i.approved_bottles for i in items),
        items=items,
    )


async def _compute_product_performance(
    db: AsyncSession,
    conditions: list,
) -> ProductPerformanceResponse:
    products = list(
        (await db.execute(select(Product).order_by(Product.id.asc()))).scalars().all()
    )
    stats: dict[int, dict] = {
        p.id: {
            "product_id": p.id,
            "product_code": p.product_code,
            "product_name": p.name,
            "report_ids": set(),
            "bottles_sold": 0,
            "revenue": 0,
        }
        for p in products
    }

    item_query = (
        select(
            ReportItem.product_id,
            ReportItem.report_id,
            ReportItem.quantity,
            ReportItem.subtotal,
        )
        .join(Report, ReportItem.report_id == Report.id)
        .where(*conditions)
    )
    rows = (await db.execute(item_query)).all()

    for prod_id, rep_id, qty, subtotal in rows:
        if prod_id in stats:
            stats[prod_id]["report_ids"].add(rep_id)
            stats[prod_id]["bottles_sold"] += qty
            stats[prod_id]["revenue"] += subtotal

    total_bottles = sum(s["bottles_sold"] for s in stats.values())
    total_revenue = sum(s["revenue"] for s in stats.values())

    items = [
        ProductPerformanceItem(
            product_id=s["product_id"],
            product_code=s["product_code"],
            product_name=s["product_name"],
            approved_reports=len(s["report_ids"]),
            bottles_sold=s["bottles_sold"],
            revenue=s["revenue"],
            contribution_percent=(
                round(s["revenue"] * 100.0 / total_revenue, 2)
                if total_revenue > 0
                else 0.0
            ),
        )
        for s in stats.values()
    ]
    items.sort(key=lambda x: (-x.bottles_sold, -x.revenue, x.product_name))

    return ProductPerformanceResponse(
        total_bottles=total_bottles,
        total_revenue=total_revenue,
        items=items,
    )


@router.get("/products", response_model=ProductPerformanceResponse)
async def get_product_performance(
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
    year: int | None = Query(None, ge=2000, le=2100, description="Filter tahun"),
    month: int | None = Query(None, ge=1, le=12, description="Filter bulan (1-12)"),
    start_date: date | None = Query(None, description="Tanggal awal (YYYY-MM-DD)"),
    end_date: date | None = Query(None, description="Tanggal akhir (YYYY-MM-DD)"),
    freelancer_id: int | None = Query(
        None, description="Filter ID freelancer (Khusus Manajemen)"
    ),
) -> ProductPerformanceResponse:
    """Product Performance (jumlah botol, omzet, dan persentase kontribusi)."""
    start_dt, end_dt, _, _ = _resolve_date_range(year, month, start_date, end_date)
    conditions = _build_report_conditions(
        current_user, freelancer_id, start_dt, end_dt, approved_only=True
    )
    return await _compute_product_performance(db, conditions)


@router.get("/freelancers", response_model=FreelancerPerformanceResponse)
async def get_freelancer_performance(
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(require_management)],
    year: int | None = Query(None, ge=2000, le=2100, description="Filter tahun"),
    month: int | None = Query(None, ge=1, le=12, description="Filter bulan (1-12)"),
    start_date: date | None = Query(None, description="Tanggal awal (YYYY-MM-DD)"),
    end_date: date | None = Query(None, description="Tanggal akhir (YYYY-MM-DD)"),
) -> FreelancerPerformanceResponse:
    """Freelancer Performance / Contribution (Khusus Manajemen)."""
    start_dt, end_dt, _, _ = _resolve_date_range(year, month, start_date, end_date)

    freelancers = list(
        (
            await db.execute(
                select(User)
                .where(User.role == UserRole.FREELANCER)
                .order_by(User.id.asc())
            )
        )
        .scalars()
        .all()
    )

    stats: dict[int, dict] = {
        u.id: {
            "freelancer_id": u.id,
            "freelancer_code": u.freelancer_code,
            "freelancer_name": u.name,
            "approved_reports": 0,
            "bottles_sold": 0,
            "revenue": 0,
            "commission": 0,
            "management_share": 0,
        }
        for u in freelancers
    }

    conditions = _build_report_conditions(
        current_user, None, start_dt, end_dt, approved_only=True
    )
    query = select(
        Report.freelancer_id,
        Report.total_bottles,
        Report.total_omzet,
        Report.commission_amount,
        Report.management_share,
    ).where(*conditions)

    rows = (await db.execute(query)).all()
    for fl_id, bottles, omzet, commission, mgmt_share in rows:
        if fl_id in stats:
            stats[fl_id]["approved_reports"] += 1
            stats[fl_id]["bottles_sold"] += bottles
            stats[fl_id]["revenue"] += omzet
            stats[fl_id]["commission"] += commission
            stats[fl_id]["management_share"] += mgmt_share

    total_bottles = sum(s["bottles_sold"] for s in stats.values())
    total_revenue = sum(s["revenue"] for s in stats.values())
    total_commission = sum(s["commission"] for s in stats.values())

    items = [
        FreelancerPerformanceItem(
            freelancer_id=s["freelancer_id"],
            freelancer_code=s["freelancer_code"],
            freelancer_name=s["freelancer_name"],
            approved_reports=s["approved_reports"],
            bottles_sold=s["bottles_sold"],
            revenue=s["revenue"],
            commission=s["commission"],
            management_share=s["management_share"],
            contribution_percent=(
                round(s["revenue"] * 100.0 / total_revenue, 2)
                if total_revenue > 0
                else 0.0
            ),
        )
        for s in stats.values()
    ]
    items.sort(key=lambda x: (-x.bottles_sold, -x.revenue, x.freelancer_name))

    return FreelancerPerformanceResponse(
        total_bottles=total_bottles,
        total_revenue=total_revenue,
        total_commission=total_commission,
        items=items,
    )


@router.get("/me", response_model=FreelancerDashboardResponse)
async def get_freelancer_personal_dashboard(
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(require_freelancer)],
    year: int | None = Query(None, ge=2000, le=2100, description="Filter tahun"),
    month: int | None = Query(None, ge=1, le=12, description="Filter bulan (1-12)"),
    start_date: date | None = Query(None, description="Tanggal awal (YYYY-MM-DD)"),
    end_date: date | None = Query(None, description="Tanggal akhir (YYYY-MM-DD)"),
    as_of_date: date | None = Query(
        None,
        description="Tanggal uji (YYYY-MM-DD) untuk simulasi pengakuan komisi akhir bulan",
    ),
) -> FreelancerDashboardResponse:
    """Dashboard pribadi Freelancer (KPI, produk terlaris, & rekap pengakuan komisi akhir bulan)."""
    eval_date = as_of_date or datetime.now(UTC).date()

    kpi = await get_dashboard_kpi(
        db=db,
        current_user=current_user,
        year=year,
        month=month,
        start_date=start_date,
        end_date=end_date,
        freelancer_id=None,
    )

    start_dt, end_dt, _, _ = _resolve_date_range(year, month, start_date, end_date)
    approved_conditions = _build_report_conditions(
        current_user, None, start_dt, end_dt, approved_only=True
    )

    product_perf = await _compute_product_performance(db, approved_conditions)
    top_products = [p for p in product_perf.items if p.bottles_sold > 0]

    # Rekap komisi per bulan dengan aturan pengakuan akhir bulan berdasarkan eval_date
    rows = (
        await db.execute(
            select(
                Report.report_date,
                Report.total_bottles,
                Report.total_omzet,
                Report.commission_amount,
            ).where(*approved_conditions)
        )
    ).all()

    monthly_map: dict[tuple[int, int], dict] = {}
    for r_date, bottles, omzet, commission in rows:
        key = (r_date.year, r_date.month)
        if key not in monthly_map:
            monthly_map[key] = {
                "reports": 0,
                "bottles": 0,
                "revenue": 0,
                "commission": 0,
            }
        monthly_map[key]["reports"] += 1
        monthly_map[key]["bottles"] += bottles
        monthly_map[key]["revenue"] += omzet
        monthly_map[key]["commission"] += commission

    recap: list[MonthlyCommissionRecapItem] = []
    recognized_total = 0
    estimated_total = 0

    for y, m in sorted(monthly_map.keys()):
        data = monthly_map[(y, m)]
        month_end = date(y, m, calendar.monthrange(y, m)[1])
        is_recognized = eval_date >= month_end
        rec_status = "recognized" if is_recognized else "estimated"

        if is_recognized:
            recognized_total += data["commission"]
        else:
            estimated_total += data["commission"]

        recap.append(
            MonthlyCommissionRecapItem(
                sale_month=f"{y:04d}-{m:02d}",
                approved_reports=data["reports"],
                approved_bottles=data["bottles"],
                revenue=data["revenue"],
                commission=data["commission"],
                recognition_status=rec_status,
            )
        )

    return FreelancerDashboardResponse(
        freelancer_id=current_user.id,
        freelancer_name=current_user.name,
        freelancer_code=current_user.freelancer_code,
        as_of_date=eval_date,
        kpi=kpi,
        recognized_commission_total=recognized_total,
        estimated_commission_total=estimated_total,
        monthly_commission_recap=recap,
        top_products=top_products,
    )


@router.get("/commissions/monthly", response_model=ManagementMonthlyCommissionResponse)
async def get_management_monthly_commission_recap(
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(require_management)],
    year: int = Query(2026, ge=2000, le=2100, description="Tahun rekap komisi"),
    month: int = Query(..., ge=1, le=12, description="Bulan rekap komisi (1-12)"),
    as_of_date: date | None = Query(
        None,
        description="Tanggal uji (YYYY-MM-DD) untuk simulasi pengakuan komisi akhir bulan",
    ),
) -> ManagementMonthlyCommissionResponse:
    """Rekap pengakuan komisi akhir bulan seluruh freelancer (Khusus Manajemen).

    Mendukung skenario tanggal uji (`as_of_date`) agar tim dapat menguji status
    'estimated' (tengah bulan) vs 'recognized' (akhir bulan) tanpa menunggu pergantian bulan.
    """
    eval_date = as_of_date or datetime.now(UTC).date()
    last_day = calendar.monthrange(year, month)[1]
    month_end = date(year, month, last_day)
    rec_status = "recognized" if eval_date >= month_end else "estimated"

    start_dt = datetime(year, month, 1, tzinfo=UTC)
    end_dt = datetime(year, month, last_day, tzinfo=UTC) + timedelta(days=1)

    freelancers = list(
        (
            await db.execute(
                select(User)
                .where(User.role == UserRole.FREELANCER)
                .order_by(User.id.asc())
            )
        )
        .scalars()
        .all()
    )

    stats: dict[int, dict] = {
        u.id: {
            "freelancer_id": u.id,
            "freelancer_code": u.freelancer_code,
            "freelancer_name": u.name,
            "approved_reports": 0,
            "approved_bottles": 0,
            "revenue": 0,
            "commission": 0,
            "management_share": 0,
        }
        for u in freelancers
    }

    rows = (
        await db.execute(
            select(
                Report.freelancer_id,
                Report.total_bottles,
                Report.total_omzet,
                Report.commission_amount,
                Report.management_share,
            ).where(
                Report.status == ReportStatus.APPROVED,
                Report.report_date >= start_dt,
                Report.report_date < end_dt,
            )
        )
    ).all()

    for fl_id, bottles, omzet, commission, mgmt_share in rows:
        if fl_id in stats:
            stats[fl_id]["approved_reports"] += 1
            stats[fl_id]["approved_bottles"] += bottles
            stats[fl_id]["revenue"] += omzet
            stats[fl_id]["commission"] += commission
            stats[fl_id]["management_share"] += mgmt_share

    items = [FreelancerMonthlyCommissionItem(**s) for s in stats.values()]
    items.sort(key=lambda x: (-x.commission, -x.revenue, x.freelancer_name))

    return ManagementMonthlyCommissionResponse(
        year=year,
        month=month,
        sale_month=f"{year:04d}-{month:02d}",
        month_end_date=month_end,
        as_of_date=eval_date,
        recognition_status=rec_status,
        total_bottles=sum(i.approved_bottles for i in items),
        total_revenue=sum(i.revenue for i in items),
        total_commission=sum(i.commission for i in items),
        total_management_share=sum(i.management_share for i in items),
        items=items,
    )


def _build_period_label(
    year: int | None,
    month: int | None,
    start_date: date | None,
    end_date: date | None,
) -> str:
    if start_date is not None or end_date is not None:
        left = start_date.strftime("%d/%m/%Y") if start_date else "awal data"
        right = end_date.strftime("%d/%m/%Y") if end_date else "sekarang"
        return f"{left} s/d {right}"
    if year is not None and month is not None:
        return f"{MONTH_NAMES_ID[month]} {year}"
    if year is not None:
        return f"Tahun {year}"
    return "seluruh periode"


@router.get("/summary", response_model=DashboardSummaryResponse)
async def get_dashboard_summary(
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(require_management)],
    year: int | None = Query(None, ge=2000, le=2100, description="Filter tahun"),
    month: int | None = Query(None, ge=1, le=12, description="Filter bulan (1-12)"),
    start_date: date | None = Query(None, description="Tanggal awal (YYYY-MM-DD)"),
    end_date: date | None = Query(None, description="Tanggal akhir (YYYY-MM-DD)"),
) -> DashboardSummaryResponse:
    """Ringkasan naratif performa penjualan untuk dashboard manajemen.

    Dihasilkan oleh Generative AI (LLM) bila dikonfigurasi, dengan fallback
    otomatis ke ringkasan berbasis template agar endpoint selalu tersedia.
    """
    start_dt, end_dt, p_start, p_end = _resolve_date_range(
        year, month, start_date, end_date
    )

    kpi = await get_dashboard_kpi(
        db=db,
        current_user=current_user,
        year=year,
        month=month,
        start_date=start_date,
        end_date=end_date,
        freelancer_id=None,
    )

    approved_conditions = _build_report_conditions(
        current_user, None, start_dt, end_dt, approved_only=True
    )
    product_perf = await _compute_product_performance(db, approved_conditions)

    freelancer_perf = await get_freelancer_performance(
        db=db,
        current_user=current_user,
        year=year,
        month=month,
        start_date=start_date,
        end_date=end_date,
    )

    trend_year = year or datetime.now(UTC).year
    annual_trend = await get_annual_sales_trend(
        db=db,
        current_user=current_user,
        year=trend_year,
        freelancer_id=None,
    )

    anomaly_conditions = []
    if start_dt is not None:
        anomaly_conditions.append(Report.report_date >= start_dt)
    if end_dt is not None:
        anomaly_conditions.append(Report.report_date < end_dt)
    anomaly_conditions.append(Report.is_flagged_anomaly.is_(True))
    anomaly_reports = (
        await db.scalar(select(func.count(Report.id)).where(*anomaly_conditions)) or 0
    )

    best_month_item = max(annual_trend.items, key=lambda i: i.revenue, default=None)
    best_month = (
        {"label": best_month_item.month_label, "revenue": best_month_item.revenue}
        if best_month_item is not None and best_month_item.revenue > 0
        else None
    )

    ctx = build_context(
        period_label=_build_period_label(year, month, start_date, end_date),
        kpi=kpi.model_dump(),
        top_products=[
            {
                "name": p.product_name,
                "bottles": p.bottles_sold,
                "revenue": p.revenue,
                "share": p.contribution_percent,
            }
            for p in product_perf.items
            if p.bottles_sold > 0
        ],
        top_freelancers=[
            {
                "name": f.freelancer_name,
                "revenue": f.revenue,
                "share": f.contribution_percent,
            }
            for f in freelancer_perf.items
            if f.revenue > 0
        ],
        anomaly_reports=int(anomaly_reports),
        total_freelancers=len(freelancer_perf.items),
        best_month=best_month,
    )

    summary, highlights, source, model = await generate_summary(ctx)

    return DashboardSummaryResponse(
        period_label=ctx["period_label"],
        summary=summary,
        highlights=highlights,
        source=source,
        model=model,
        generated_at=now_utc(),
    )
