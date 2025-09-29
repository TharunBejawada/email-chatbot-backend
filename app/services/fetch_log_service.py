# app/services/fetch_log_service.py
from datetime import datetime
from sqlalchemy.orm import Session
from app.db.models import EmailFetchHistory


def start_fetch_log(db, mode: str, query: str = None, incremental: bool = False):
    log = EmailFetchHistory(
        started_at=datetime.utcnow(),
        mode=mode,
        gmail_query=query,
        incremental=incremental,
        total_emails=0,
        new_emails=0,
        duplicates=0,
        duplicates_skipped=0,   # ✅ safe now
        errors=0,
        status="running"
    )
    db.add(log)
    db.flush()
    return log



def bump_fetch_log(
    db: Session,
    log_id: int,
    processed_inc: int = 0,
    created_inc: int = 0,
    dup_inc: int = 0,
    errors_inc: int = 0,
):
    """Incrementally update processed/created/duplicate counters during fetch."""
    log = db.query(EmailFetchHistory).filter(EmailFetchHistory.id == log_id).first()
    if not log:
        return None

    log.total_emails += processed_inc
    log.new_emails += created_inc
    log.duplicates += dup_inc
    log.errors += errors_inc
    db.flush()
    return log


def finalize_fetch_log(
    db: Session,
    log_id: int,
    new_last_internal_date_ms: int = None,
    status: str = "success",
    error_message: str = None,
):
    """Mark a fetch log as finished and update final state."""
    log = db.query(EmailFetchHistory).filter(EmailFetchHistory.id == log_id).first()
    if not log:
        return None

    log.finished_at = datetime.utcnow()
    log.status = status
    if new_last_internal_date_ms:
        log.last_internal_date_ms = new_last_internal_date_ms
    if error_message:
        log.error_message = error_message

    db.flush()
    return log
