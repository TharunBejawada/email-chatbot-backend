# app/api/email.py
from fastapi import APIRouter, Query, HTTPException
from typing import Optional, Tuple, List
from datetime import datetime

from app.utils.gmail_client import fetch_recent_emails, fetch_all_emails
from app.parsers.parser_factory import ParserFactory
from app.parsers.attachment_parser import parse_pdf, parse_docx, parse_excel, parse_csv
from app.utils.whitelist_manager import is_whitelisted

from app.repositories.session import get_session
from app.services.invoice_service import (
    record_email_and_attachments,
    upsert_invoice_or_duplicate,
)
from app.services.fetch_log_service import (
    start_fetch_log,
    bump_fetch_log,
    finalize_fetch_log
)
from app.db.models import EmailFetchHistory

router = APIRouter()


# -------------------- Utility Helpers --------------------

def _best_internal_date(emails: List[dict]) -> Optional[int]:
    return max((e.get("internal_date", 0) or 0) for e in emails) if emails else None


def _merged_text(email: dict, attachment_texts: List[str]) -> str:
    """Combine subject + snippet + extracted attachment text."""
    base = f"{email.get('subject','')} {email.get('snippet','')}".strip()
    return (base + "\n\n" + "\n\n".join(t for t in attachment_texts if t)).strip()


def _extract_attachments_text(attachments: List[dict]) -> Tuple[List[dict], List[str]]:
    """Extract text from all attachments and return safe metadata + text."""
    saved, texts = [], []
    for att in attachments or []:
        fn = att.get("filename", "")
        mt = att.get("mimeType", "") or ""
        data = att.get("data")
        text = ""

        try:
            if fn.lower().endswith(".pdf"):
                text = parse_pdf(data)
            elif fn.lower().endswith(".docx"):
                text = parse_docx(data)
            elif fn.lower().endswith(".xlsx"):
                text = parse_excel(data)
            elif fn.lower().endswith(".csv"):
                text = parse_csv(data)
        except Exception:
            text = ""

        if text:
            texts.append(text)

        saved.append({
            "filename": fn,
            "mimeType": mt,
            "text_extracted": (text[:4000] if text else None)
        })
    return saved, texts


# -------------------- Fetch Emails API --------------------

@router.get("/fetch")
def fetch_emails(
    parser_type: str = Query("regex", enum=["regex", "openai"]),
    mode: str = Query("all", enum=["recent", "all"]),
    limit: int = Query(5, description="Emails to fetch (recent mode)"),
    pages: Optional[int] = Query(None, description="Pages (100 emails per page, all mode)"),
    after: Optional[str] = Query(None, description="after:YYYY/MM/DD"),
    before: Optional[str] = Query(None, description="before:YYYY/MM/DD"),
    incremental: bool = Query(True, description="Skip messages older than last synced internalDate"),
):
    try:
        # Gmail date filters
        gmail_query = ""
        if after:
            gmail_query += f" after:{after}"
        if before:
            gmail_query += f" before:{before}"
        gmail_query = gmail_query.strip() or None

        # 🪄 Find last successful internalDate for incremental sync
        last_ms = None
        with get_session() as db:
            last_log = (
                db.query(EmailFetchHistory)
                .filter(EmailFetchHistory.status == "success")
                .order_by(EmailFetchHistory.finished_at.desc())
                .first()
            )
            if incremental and last_log and last_log.last_internal_date_ms:
                last_ms = int(last_log.last_internal_date_ms)

        parser = ParserFactory.get_parser(parser_type)

        # 📜 Create a new fetch log entry
        with get_session() as db:
            log = start_fetch_log(db, mode=mode, incremental=incremental)
            log_id = log.id
            db.commit()

        # 📬 Fetch emails from Gmail
        if mode == "recent":
            raw_emails = fetch_recent_emails(limit, query=gmail_query, after_internal_date_ms=last_ms)
        else:
            raw_emails = fetch_all_emails(max_pages=pages, query=gmail_query, after_internal_date_ms=last_ms)

        parsed_payload = []
        processed = created = duplicates = 0
        newest_ms_seen = last_ms or 0

        for email in raw_emails:
            processed += 1
            newest_ms_seen = max(newest_ms_seen, int(email.get("internal_date", 0) or 0))
            sender = email.get("from", "")

            if not is_whitelisted(sender):
                continue

            saved_attachments, extracted_texts = _extract_attachments_text(email.get("attachments") or [])
            merged_text = _merged_text(email, extracted_texts)

            # Parse the email + attachment data
            quick = parser.parse(merged_text, metadata=email) or {}

            extra_meta = {
                "gmail": {
                    "gmail_message_id": email.get("gmail_message_id"),
                    "thread_id": email.get("thread_id"),
                    "internal_date": email.get("internal_date"),
                    "date_header": email.get("date_header"),
                    "message_id_header": email.get("message_id_header"),
                },
                "fields_detected": {
                    "invoice_id": quick.get("invoice_id"),
                    "vendor_name": quick.get("vendor_name"),
                    "amount": quick.get("amount"),
                    "currency": quick.get("currency"),
                    "issue_date": quick.get("issue_date"),
                    "due_date": quick.get("due_date"),
                    "status": quick.get("status"),
                },
            }

            parsed_item = {
                "subject": email.get("subject"),
                "from": sender,
                "snippet": email.get("snippet"),
                "gmail_message_id": email.get("gmail_message_id"),
                "internal_date": email.get("internal_date"),
                "attachments": [{"filename": a["filename"], "mimeType": a["mimeType"]} for a in saved_attachments],
                "parsed": quick,
            }

            with get_session() as db:
                email_row = record_email_and_attachments(
                    db=db,
                    message_id=email.get("gmail_message_id") or email.get("message_id_header") or "unknown",
                    subject=email.get("subject") or "",
                    sender=email.get("from") or "",
                    snippet=email.get("snippet") or "",
                    received_at=None,
                    attachments=saved_attachments,
                )

                persist = upsert_invoice_or_duplicate(
                    db,
                    invoice_id=quick.get("invoice_id"),
                    vendor_name=quick.get("vendor_name"),
                    amount=quick.get("amount"),
                    currency=quick.get("currency") or "INR",
                    issue_date=quick.get("issue_date"),
                    due_date=quick.get("due_date"),
                    status=quick.get("status") or "pending",
                    source_message_id=email_row.message_id,
                    sender_email=email.get("from"),
                    raw_excerpt=(email.get("snippet") or "")[:500],
                    extra_metadata=extra_meta,
                    email=email,
                    attachments=saved_attachments,
                )
                db.commit()

                if persist.get("stored"):
                    created += 1
                elif persist.get("duplicate"):
                    duplicates += 1

                parsed_item["db"] = persist

            parsed_payload.append(parsed_item)

            # 📊 Incrementally update log
            with get_session() as db:
                bump_fetch_log(
                    db,
                    log_id=log.id,
                    processed_inc=1,
                    created_inc=1 if parsed_item["db"].get("stored") else 0,
                    dup_inc=1 if parsed_item["db"].get("duplicate") else 0,
                )
                db.commit()

        # ✅ Finalize fetch log
        with get_session() as db:
            finalize_fetch_log(
                db,
                log_id=log.id,
                new_last_internal_date_ms=(newest_ms_seen or last_ms),
                status="success",
                error_message=None
            )
            db.commit()

        return {
            "emails": parsed_payload,
            "count": len(parsed_payload),
            "mode": mode,
            "limit": limit if mode == "recent" else None,
            "pages": pages if mode == "all" else None,
            "after": after,
            "before": before,
            "incremental": incremental,
            "stats": {"processed": processed, "created": created, "duplicates": duplicates},
        }

    except Exception as e:
        # Finalize fetch log with failure if exception occurs
        with get_session() as db:
            finalize_fetch_log(db, log_id=log.id if 'log' in locals() else None,
                               status="failed", error_message=str(e))
            db.commit()
        raise HTTPException(status_code=500, detail=f"Failed to fetch emails: {e}")
