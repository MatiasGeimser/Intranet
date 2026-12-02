from sqlalchemy import Column, Integer, String, DateTime, ForeignKey, Table
from sqlalchemy.orm import relationship, backref
from datetime import datetime, timezone
from app.core.database import Base

# Personas con vista a un proyecto. Sin filas = proyecto visible para todos.
note_viewers = Table(
    "note_viewers",
    Base.metadata,
    Column("note_id", Integer, ForeignKey("notes.id", ondelete="CASCADE"), primary_key=True),
    Column("user_id", Integer, ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True),
)


class Note(Base):
    __tablename__ = "notes"

    id = Column(Integer, primary_key=True, index=True)
    title = Column(String(100), nullable=False)
    created_by_id = Column(Integer, ForeignKey("users.id", ondelete="CASCADE"), nullable=False)
    created_at = Column(DateTime, default=lambda: datetime.now(timezone.utc), nullable=False)
    area_id = Column(Integer, ForeignKey("areas.id", ondelete="CASCADE"), nullable=True)

    # Relationships
    creator = relationship("User", foreign_keys=[created_by_id], backref=backref("created_notes", cascade="all, delete-orphan"))
    tasks = relationship("Task", back_populates="note", cascade="all, delete-orphan")
    area = relationship("Area", back_populates="notes")
    viewers = relationship("User", secondary=note_viewers, lazy="selectin")

    @property
    def viewer_ids(self) -> list[int]:
        return sorted(user.id for user in self.viewers)

    def has_full_view(self, user) -> bool:
        """Creador y personas con vista ven todas las tareas (solo si el proyecto es restringido)."""
        return bool(self.viewers) and (self.created_by_id == user.id or any(v.id == user.id for v in self.viewers))
