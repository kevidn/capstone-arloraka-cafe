from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Integer
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.user import User


class SalesTarget(Base, TimestampMixin):
    __tablename__ = "sales_targets"

    id: Mapped[int] = mapped_column(primary_key=True, index=True)
    year: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    month: Mapped[int] = mapped_column(Integer, nullable=False, index=True)
    freelancer_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=True,
        index=True,
    )  # None = target global Arloraka Coffee
    target_bottles: Mapped[int] = mapped_column(Integer, nullable=False)
    target_revenue: Mapped[int | None] = mapped_column(Integer, nullable=True)

    freelancer: Mapped["User | None"] = relationship("User", lazy="joined")
