from sqlalchemy import Column, Integer, String, ForeignKey
from sqlalchemy.orm import relationship
from crmevent.db.base import Base

class Users(Base):
    __tablename__ = "users"

    id = Column(Integer, primary_key=True, index=True)
    email = Column(String, unique=True, index=True, nullable=False)
    password_hash = Column(String, nullable=False)
    is_active = Column(Integer, default=1)
    role = Column(String, nullable=False, default="commercial")
    
    
    opportunities = relationship(
        "Opportunity",
        back_populates="commercial"
    )

    assigned_events = relationship(
        "Event",
        back_populates="assigned_user"
    )

    assigned_quotes = relationship(
        "Quote",
        back_populates="assigned_user"
    )
    assigned_invoices = relationship(
        "Invoice",
        back_populates="assigned_user"
    )
    notifications = relationship(
        "Notification",
        back_populates="user",
        cascade="all, delete-orphan",
    )
    manager_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)
    assigned_tasks = relationship("Task", foreign_keys="Task.assigned_user_id", back_populates="assigned_user", cascade="all, delete-orphan")
    created_tasks = relationship("Task", foreign_keys="Task.created_by_id", back_populates="created_by", cascade="all, delete-orphan")
