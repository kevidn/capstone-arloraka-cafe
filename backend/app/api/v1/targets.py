import calendar
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user, get_db, require_management
from app.models.report import Report, ReportStatus
from app.models.target import SalesTarget
from app.models.user import User, UserRole
from app.schemas.target import SalesTargetResponse, SalesTargetUpsert

router = APIRouter(prefix="/targets", tags=["targets"])


async def _enrich_target(target: SalesTarget, db: AsyncSession) -> SalesTargetResponse:
    last_day = calendar.monthrange(target.year, target.month)[1]
    start_dt = datetime(target.year, target.month, 1, tzinfo=UTC)
    end_dt = datetime(target.year, target.month, last_day, tzinfo=UTC) + timedelta(
        days=1
    )

    conditions = [
        Report.status == ReportStatus.APPROVED,
        Report.report_date >= start_dt,
        Report.report_date < end_dt,
    ]
    if target.freelancer_id is not None:
        conditions.append(Report.freelancer_id == target.freelancer_id)

    rows = (
        await db.execute(
            select(Report.total_bottles, Report.total_omzet).where(*conditions)
        )
    ).all()

    actual_bottles = sum(b for b, _ in rows)
    actual_revenue = sum(r for _, r in rows)
    achievement_percent = (
        round(actual_bottles * 100.0 / target.target_bottles, 2)
        if target.target_bottles > 0
        else 0.0
    )

    return SalesTargetResponse(
        id=target.id,
        year=target.year,
        month=target.month,
        sale_month=f"{target.year:04d}-{target.month:02d}",
        freelancer_id=target.freelancer_id,
        freelancer_name=target.freelancer.name if target.freelancer else None,
        target_bottles=target.target_bottles,
        target_revenue=target.target_revenue,
        actual_bottles=actual_bottles,
        actual_revenue=actual_revenue,
        achievement_percent=achievement_percent,
        target_status="configured",
        created_at=target.created_at,
        updated_at=target.updated_at,
    )


@router.post(
    "", response_model=SalesTargetResponse, status_code=status.HTTP_201_CREATED
)
async def upsert_sales_target(
    target_in: SalesTargetUpsert,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(require_management)],
) -> SalesTargetResponse:
    """Membuat atau memperbarui target penjualan bulanan (global atau per freelancer, Khusus Manajemen)."""
    if target_in.freelancer_id is not None:
        fl = (
            await db.execute(
                select(User).where(
                    User.id == target_in.freelancer_id,
                    User.role == UserRole.FREELANCER,
                )
            )
        ).scalar_one_or_none()
        if not fl:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail=f"Freelancer dengan ID {target_in.freelancer_id} tidak ditemukan.",
            )

    query = select(SalesTarget).where(
        SalesTarget.year == target_in.year,
        SalesTarget.month == target_in.month,
    )
    if target_in.freelancer_id is None:
        query = query.where(SalesTarget.freelancer_id.is_(None))
    else:
        query = query.where(SalesTarget.freelancer_id == target_in.freelancer_id)

    existing = (await db.execute(query)).scalar_one_or_none()
    if existing:
        existing.target_bottles = target_in.target_bottles
        existing.target_revenue = target_in.target_revenue
        target = existing
    else:
        target = SalesTarget(
            year=target_in.year,
            month=target_in.month,
            freelancer_id=target_in.freelancer_id,
            target_bottles=target_in.target_bottles,
            target_revenue=target_in.target_revenue,
        )
        db.add(target)

    await db.commit()
    await db.refresh(target)
    return await _enrich_target(target, db)


@router.get("", response_model=list[SalesTargetResponse])
async def list_sales_targets(
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(get_current_user)],
    year: int | None = Query(None, ge=2000, le=2100),
    month: int | None = Query(None, ge=1, le=12),
    freelancer_id: int | None = Query(
        None, description="Filter ID freelancer (Khusus Manajemen)"
    ),
) -> list[SalesTargetResponse]:
    """Mengambil daftar target penjualan beserta realisasi & persentase pencapaiannya."""
    query = select(SalesTarget).order_by(
        SalesTarget.year.desc(), SalesTarget.month.desc(), SalesTarget.id.asc()
    )
    if year is not None:
        query = query.where(SalesTarget.year == year)
    if month is not None:
        query = query.where(SalesTarget.month == month)

    if current_user.role == UserRole.FREELANCER:
        # Freelancer hanya melihat target global (null) dan target pribadinya sendiri
        query = query.where(
            or_(
                SalesTarget.freelancer_id.is_(None),
                SalesTarget.freelancer_id == current_user.id,
            )
        )
    elif freelancer_id is not None:
        query = query.where(SalesTarget.freelancer_id == freelancer_id)

    targets = list((await db.execute(query)).scalars().all())
    return [await _enrich_target(t, db) for t in targets]


@router.delete("/{target_id}", status_code=status.HTTP_200_OK)
async def delete_sales_target(
    target_id: int,
    db: Annotated[AsyncSession, Depends(get_db)],
    current_user: Annotated[User, Depends(require_management)],
) -> dict[str, str]:
    """Menghapus target penjualan (Khusus Manajemen)."""
    target = (
        await db.execute(select(SalesTarget).where(SalesTarget.id == target_id))
    ).scalar_one_or_none()
    if not target:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Target dengan ID {target_id} tidak ditemukan.",
        )

    await db.delete(target)
    await db.commit()
    return {"message": f"Target penjualan ID {target_id} berhasil dihapus."}
