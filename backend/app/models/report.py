import enum
from datetime import UTC, datetime
from typing import TYPE_CHECKING

from sqlalchemy import (
    JSON,
    Boolean,
    DateTime,
    Enum,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.product import Product
    from app.models.proof import Proof
    from app.models.user import User


class ReportStatus(enum.StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    REVISION = "revision"


class Report(Base, TimestampMixin):
    __tablename__ = "reports"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    freelancer_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    report_date: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )
    source_transaction_id: Mapped[str | None] = mapped_column(
        String(50), unique=True, index=True, nullable=True
    )
    payment_method: Mapped[str | None] = mapped_column(String(50), nullable=True)
    sale_location: Mapped[str | None] = mapped_column(String(150), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    status: Mapped[ReportStatus] = mapped_column(
        Enum(ReportStatus, native_enum=False),
        default=ReportStatus.PENDING,
        nullable=False,
        index=True,
    )
    revision_notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    # Computed financial values
    total_bottles: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    total_omzet: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    commission_amount: Mapped[int] = mapped_column(
        Integer, default=0, nullable=False
    )  # 10% ceiling
    management_share: Mapped[int] = mapped_column(Integer, default=0, nullable=False)

    # AI Anomaly Detection results (populated by Isolation Forest scoring service)
    is_flagged_anomaly: Mapped[bool] = mapped_column(
        Boolean, default=False, nullable=False
    )
    anomaly_reasons: Mapped[list | None] = mapped_column(
        JSON, nullable=True
    )  # list of {"code": str, "message": str}
    scoring_status: Mapped[str | None] = mapped_column(
        String(30), nullable=True
    )  # scored, excluded_location, no_training_reference, error
    model_version: Mapped[str | None] = mapped_column(String(20), nullable=True)
    model_score: Mapped[float | None] = mapped_column(Float, nullable=True)
    model_threshold: Mapped[float | None] = mapped_column(Float, nullable=True)

    # Relationships
    freelancer: Mapped["User"] = relationship("User", back_populates="reports")
    items: Mapped[list["ReportItem"]] = relationship(
        "ReportItem",
        back_populates="report",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    proofs: Mapped[list["Proof"]] = relationship(
        "Proof",
        back_populates="report",
        cascade="all, delete-orphan",
        lazy="selectin",
    )
    histories: Mapped[list["ReportHistory"]] = relationship(
        "ReportHistory",
        back_populates="report",
        cascade="all, delete-orphan",
        order_by="ReportHistory.created_at.asc()",
        lazy="selectin",
    )


class ReportHistory(Base):
    __tablename__ = "report_histories"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    report_id: Mapped[int] = mapped_column(
        ForeignKey("reports.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    actor_id: Mapped[int] = mapped_column(
        ForeignKey("users.id", ondelete="RESTRICT"),
        nullable=False,
    )
    action: Mapped[str] = mapped_column(
        String(50), nullable=False
    )  # created, verified, revised
    from_status: Mapped[str | None] = mapped_column(String(20), nullable=True)
    to_status: Mapped[str] = mapped_column(String(20), nullable=False)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        nullable=False,
    )

    report: Mapped["Report"] = relationship("Report", back_populates="histories")
    actor: Mapped["User"] = relationship("User", lazy="joined")


class ReportItem(Base, TimestampMixin):
    __tablename__ = "report_items"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    report_id: Mapped[int] = mapped_column(
        ForeignKey("reports.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    product_id: Mapped[int] = mapped_column(
        ForeignKey("products.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price: Mapped[int] = mapped_column(Integer, nullable=False)
    subtotal: Mapped[int] = mapped_column(Integer, nullable=False)

    # Relationships
    report: Mapped["Report"] = relationship("Report", back_populates="items")
    product: Mapped["Product"] = relationship("Product", lazy="joined")
