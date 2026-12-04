from sqlalchemy import Column, Integer, String, ForeignKey
from sqlalchemy.orm import relationship
from crmevent.db.base import Base

class Company(Base):
    __tablename__ = "companies"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String, nullable=False)
    address = Column(String, nullable=True)
    postal_code = Column(String, nullable=True)
    city = Column(String, nullable=True)
    country = Column(String, nullable=True)
    email = Column(String, nullable=True)
    phone = Column(String, nullable=True)
    siret = Column(String, nullable=True)
    vat_number = Column(String, nullable=True)
    created_at = Column(String, nullable=False)
    updated_at = Column(String, nullable=False)
    owner_id = Column(Integer, ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True)

    contacts = relationship("Contact", back_populates="company")
    opportunities = relationship("Opportunity", back_populates="company")
    events = relationship("Event", back_populates="company")
    quotes = relationship("Quote", back_populates="company")
    invoices = relationship("Invoice", back_populates="company")
