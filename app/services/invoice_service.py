# app/services/invoice_service.py
import hashlib
import json
from datetime import datetime, timedelta, date
from typing import Any, Dict, Optional

from sqlalchemy.orm import Session
from app.db.models import Vendor, Invoice, InvoiceDuplicate, Email, Attachment, InvoiceStatus


def _hash_essentials(invoice_id: str, vendor: str | None, amount_val: float | None,
                     due_date: date | None, raw: str | None) -> str:
    s = f"{invoice_id}|{vendor or ''}|{amount_val if amount_val is not None else ''}|{due_date or ''}|{raw or ''}"
    return hashlib.sha256(s.encode("utf-8")).hexdigest()


def get_or_create_vendor(db: Session, vendor_name: str | None, sender_email: str | None) -> Vendor:
    name = (vendor_name or (sender_email.split("@")[1] if sender_email and "@" in sender_email else "unknown")).strip() or "unknown"
    domain = sender_email.split("@")[1] if sender_email and "@" in sender_email else None

    existing = db.query(Vendor).filter(Vendor.name == name).first()
    if existing:
        return existing

    v = Vendor(name=name, email_domain=domain, primary_email=sender_email)
    db.add(v)
    db.flush()
    return v


def record_email_and_attachments(db: Session, message_id: str, subject: str, sender: str, snippet: str,
                                 received_at: datetime | None, attachments: list[dict]) -> Email:
    # Idempotent on message_id
    e = db.query(Email).filter(Email.message_id == message_id).first()
    if not e:
        e = Email(message_id=message_id, subject=subject, sender=sender, snippet=snippet, received_at=received_at)
        db.add(e)
        db.flush()

    # Store attachment metadata and (optionally) extracted text later elsewhere
    for att in attachments or []:
        sha256 = hashlib.sha256(att["data"]).hexdigest() if att.get("data") else None
        a = Attachment(
            email_id=e.id,
            filename=att.get("filename") or "unknown",
            mime_type=att.get("mimeType"),
            sha256=sha256,
            text_extracted=att.get("text_extracted"),  # this is text; safe for DB
        )
        db.add(a)
    return e


def _try_date(s: Optional[str]) -> Optional[date]:
    if not s:
        return None
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y", "%b %d, %Y", "%B %d, %Y", "%m/%d/%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except Exception:
            continue
    return None


def _parse_amount(amount: Optional[str]) -> float:
    if not amount:
        return 0.0
    cleaned = str(amount)
    # strip common currency tokens
    for tok in ["₹", "INR", "$", "USD", "INR ", "Rs.", "Rs"]:
        cleaned = cleaned.replace(tok, "")
    cleaned = cleaned.replace(",", "").strip()
    try:
        return float(cleaned)
    except Exception:
        return 0.0


def _fallback_invoice_id(email: Dict[str, Any], attachments: list[dict]) -> str:
    """
    Heuristic fallback when parser couldn't find invoice_id.
    If you have AI extracted hints in meta, you can enrich here too.
    """
    subj = (email.get("subject") or "").strip() or "no-subject"
    date_hdr = (email.get("date_header") or "").strip() or "no-date"
    base = subj[:40].replace(" ", "_")
    return f"{base}_{date_hdr}".replace(":", "_").replace(",", "_")


def _sanitize_jsonable(d: Optional[Dict[str, Any]]) -> Dict[str, Any]:
    """
    Ensure there are no bytes or unserializable objects in dict for JSONB.
    Truncate any huge strings.
    """
    out: Dict[str, Any] = {}
    if not isinstance(d, dict):
        return out

    def to_jsonable(val: Any) -> Any:
        if isinstance(val, (str, int, float, bool)) or val is None:
            if isinstance(val, str) and len(val) > 20000:
                return val[:20000] + "...[truncated]"
            return val
        if isinstance(val, (list, tuple)):
            return [to_jsonable(x) for x in val]
        if isinstance(val, dict):
            return {str(k): to_jsonable(v) for k, v in val.items()}
        # drop bytes and other unknowns
        return f"[unsupported:{type(val).__name__}]"

    for k, v in d.items():
        out[str(k)] = to_jsonable(v)
    return out


def upsert_invoice_or_duplicate(
    db: Session,
    *,
    invoice_id: str | None,
    vendor_name: str | None,
    amount: str | None,
    currency: str | None,
    issue_date: str | None,
    due_date: str | None,
    status: str | None,
    source_message_id: str | None,
    sender_email: str | None,
    raw_excerpt: str | None,
    extra_metadata: Optional[Dict[str, Any]] = None,
    email: dict | None = None,          # not stored in JSONB; only for fallback logic
    attachments: list | None = None,    # not stored in JSONB; only for fallback logic
) -> dict:
    # Fallback invoice_id if missing
    if not invoice_id:
        invoice_id = _fallback_invoice_id(email or {}, attachments or [])

    vendor = get_or_create_vendor(db, vendor_name, sender_email)

    norm_status = InvoiceStatus(status) if (status in InvoiceStatus.__members__) else InvoiceStatus.pending
    currency = (currency or "INR").upper()[:8]
    amount_val = _parse_amount(amount)
    issue_date_val = _try_date(issue_date) or datetime.utcnow().date()
    due_date_val = _try_date(due_date) or (issue_date_val + timedelta(days=30))

    content_hash = _hash_essentials(invoice_id, vendor.name, amount_val, due_date_val, raw_excerpt)

    inv = (
        db.query(Invoice)
        .filter(Invoice.invoice_id == invoice_id, Invoice.vendor_id == vendor.id)
        .first()
    )

    safe_meta = _sanitize_jsonable(extra_metadata)

    if not inv:
        inv = Invoice(
            invoice_id=invoice_id,
            vendor_id=vendor.id,
            amount=amount_val,
            currency=currency,
            issue_date=issue_date_val,
            due_date=due_date_val,
            status=norm_status,
            source_message_id=source_message_id,
            sender_email=sender_email,
            content_hash=content_hash,
            raw_excerpt=(raw_excerpt or "")[:2000],
            extra_metadata=safe_meta,   # JSONB safe
        )
        db.add(inv)
        db.flush()
        return {"stored": True, "duplicate": False, "invoice_db_id": inv.id}

    # Duplicate or correction
    reason = "resend" if inv.content_hash == content_hash else "correction"
    diff = {}
    if inv.content_hash != content_hash:
        diff = {
            "old": {"amount": str(inv.amount), "due_date": str(inv.due_date), "status": inv.status.value},
            "new": {"amount": amount_val, "due_date": str(due_date_val), "status": norm_status.value}
        }

    dup = InvoiceDuplicate(
        invoice_id_fk=inv.id,
        duplicate_message_id=source_message_id,
        received_at=datetime.utcnow(),
        reason=reason,
        diff=diff,
        raw_text=(raw_excerpt or "")[:4000]
    )
    db.add(dup)
    db.flush()

    return {"stored": False, "duplicate": True, "invoice_db_id": inv.id, "duplicate_id": dup.id}
