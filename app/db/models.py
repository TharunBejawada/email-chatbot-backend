from sqlalchemy import (
    Column, Integer, String, Date, DateTime, Numeric, ForeignKey, Enum, UniqueConstraint, Text, Boolean
)
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import relationship, Mapped, mapped_column
from datetime import datetime
import enum
from sqlalchemy import Text
from sqlalchemy import func

from .db import Base

class InvoiceStatus(enum.Enum):
    pending = "pending"
    paid = "paid"
    overdue = "overdue"
    canceled = "canceled"

class Vendor(Base):
    __tablename__ = "vendors"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255), index=True)
    email_domain: Mapped[str | None] = mapped_column(String(255), nullable=True)
    primary_email: Mapped[str | None] = mapped_column(String(255), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    invoices = relationship("Invoice", back_populates="vendor")

class Email(Base):
    __tablename__ = "emails"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    message_id: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    subject: Mapped[str | None] = mapped_column(String(512))
    sender: Mapped[str | None] = mapped_column(String(512))
    snippet: Mapped[str | None] = mapped_column(String(1024))
    received_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    attachments = relationship("Attachment", back_populates="email")

class Attachment(Base):
    __tablename__ = "attachments"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    email_id: Mapped[int] = mapped_column(Integer, ForeignKey("emails.id", ondelete="CASCADE"))
    filename: Mapped[str] = mapped_column(String(512))
    mime_type: Mapped[str | None] = mapped_column(String(255))
    sha256: Mapped[str | None] = mapped_column(String(64))
    text_extracted: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    email = relationship("Email", back_populates="attachments")

class Invoice(Base):
    __tablename__ = "invoices"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    invoice_id: Mapped[str] = mapped_column(String(255), index=True)
    vendor_id: Mapped[int] = mapped_column(Integer, ForeignKey("vendors.id", ondelete="RESTRICT"))
    amount: Mapped[Numeric] = mapped_column(Numeric(12, 2))
    currency: Mapped[str | None] = mapped_column(String(8))
    issue_date: Mapped[Date | None] = mapped_column(Date, nullable=True)
    due_date: Mapped[Date | None] = mapped_column(Date, nullable=True)
    status: Mapped[InvoiceStatus] = mapped_column(Enum(InvoiceStatus), default=InvoiceStatus.pending)

    source_message_id: Mapped[str | None] = mapped_column(String(255))
    sender_email: Mapped[str | None] = mapped_column(String(255))
    content_hash: Mapped[str | None] = mapped_column(String(64))
    raw_excerpt: Mapped[str | None] = mapped_column(Text)

    # 🆕 store extra fields here (account_number, delivery_date, items_count, etc.)
    extra_metadata: Mapped[dict | None] = mapped_column(JSONB, nullable=True)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

    vendor = relationship("Vendor", back_populates="invoices")

    __table_args__ = (
        UniqueConstraint("invoice_id", "vendor_id", name="uq_invoice_vendor"),
    )

class InvoiceDuplicate(Base):
    __tablename__ = "invoice_duplicates"
    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    invoice_id_fk: Mapped[int] = mapped_column(Integer, ForeignKey("invoices.id", ondelete="CASCADE"))
    duplicate_message_id: Mapped[str | None] = mapped_column(String(255), index=True)
    received_at: Mapped[datetime | None] = mapped_column(DateTime)
    reason: Mapped[str | None] = mapped_column(String(255))  # e.g., "resend", "correction", "unknown"
    diff: Mapped[dict | None] = mapped_column(JSONB)  # any differences vs master
    raw_text: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=datetime.utcnow)

class EmailFetchHistory(Base):
    __tablename__ = "email_fetch_history"

    id = Column(Integer, primary_key=True, index=True)
    started_at = Column(DateTime, default=func.now())
    finished_at = Column(DateTime, nullable=True)
    total_emails = Column(Integer, default=0)
    new_emails = Column(Integer, default=0)
    duplicates = Column(Integer, default=0)
    duplicates_skipped = Column(Integer, default=0)   # ✅ add this field
    errors = Column(Integer, default=0)
    mode = Column(String, nullable=True)
    status = Column(String, default="running")
    gmail_query = Column(Text, nullable=True)
    incremental = Column(Boolean, default=False)
    last_internal_date_ms = Column(String, nullable=True)
