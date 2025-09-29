# app/utils/gmail_client.py
import os
import time
import base64
import ssl
import logging
from typing import List, Optional, Dict, Any
from concurrent.futures import ThreadPoolExecutor, as_completed

from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from google.auth.transport.requests import Request
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

LOGGER = logging.getLogger(__name__)
SCOPES = ["https://www.googleapis.com/auth/gmail.readonly"]

# Safety rails
MAX_WORKERS = int(os.getenv("GMAIL_MAX_WORKERS", "6"))
MSG_RETRIES = 3
ATTACH_RETRIES = 3
HTTP_TIMEOUT = 20  # seconds
MAX_ATTACHMENT_BYTES = 8 * 1024 * 1024  # 8MB per attachment safeguard


def _credentials_path() -> str:
    return os.getenv("GMAIL_TOKEN_PATH", "token.json")


def _client_secret_path() -> str:
    return os.getenv("GMAIL_CLIENT_SECRET_PATH", "credentials.json")


def _build_service(creds: Credentials):
    return build("gmail", "v1", credentials=creds, cache_discovery=False)


def get_gmail_service():
    creds = None
    token_file = _credentials_path()
    client_secret = _client_secret_path()

    if os.path.exists(token_file):
        creds = Credentials.from_authorized_user_file(token_file, SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            try:
                creds.refresh(Request())
            except Exception as e:
                LOGGER.warning("Token refresh failed (%s). Removing token.json to re-auth.", e)
                try:
                    os.remove(token_file)
                except Exception:
                    pass
                creds = None
        if not creds:
            flow = InstalledAppFlow.from_client_secrets_file(client_secret, SCOPES)
            creds = flow.run_local_server(port=0)
        with open(token_file, "w") as token:
            token.write(creds.to_json())

    return _build_service(creds)


def _list_message_ids(service, query: Optional[str], max_pages: Optional[int]) -> List[Dict[str, str]]:
    user_id = "me"
    results = []
    page_token = None
    page_count = 0

    while True:
        try:
            req = service.users().messages().list(
                userId=user_id, q=query or "", pageToken=page_token, maxResults=100
            )
            resp = req.execute()
        except HttpError as e:
            LOGGER.error("[Gmail List] HttpError: %s", e)
            break
        except Exception as e:
            LOGGER.error("[Gmail List] Unknown error: %s", e)
            break

        messages = resp.get("messages", [])
        results.extend(messages)

        page_token = resp.get("nextPageToken")
        page_count += 1
        if not page_token or (max_pages and page_count >= max_pages):
            break

    return results


def _get_message_with_retries(service, msg_id: str) -> Optional[Dict[str, Any]]:
    user_id = "me"
    for i in range(MSG_RETRIES):
        try:
            return service.users().messages().get(userId=user_id, id=msg_id, format="full").execute()
        except ssl.SSLError as e:
            LOGGER.warning("[SSL] Error fetching %s (attempt %d/%d): %s", msg_id, i + 1, MSG_RETRIES, e)
        except HttpError as e:
            LOGGER.warning("[Gmail Get] HttpError on %s (attempt %d/%d): %s", msg_id, i + 1, MSG_RETRIES, e)
        except Exception as e:
            LOGGER.warning("[Gmail Get] Unknown error on %s (attempt %d/%d): %s", msg_id, i + 1, MSG_RETRIES, e)
        time.sleep(0.6 * (i + 1))
    LOGGER.warning("⚠️ Skipping message %s after repeated failures.", msg_id)
    return None


def _get_attachment_bytes_with_retries(service, message_id: str, attachment_id: str) -> Optional[bytes]:
    user_id = "me"
    for i in range(ATTACH_RETRIES):
        try:
            att = service.users().messages().attachments().get(
                userId=user_id, messageId=message_id, id=attachment_id
            ).execute()
            data_b64 = att.get("data")
            if not data_b64:
                return None
            raw = base64.urlsafe_b64decode(data_b64.encode("utf-8"))
            if len(raw) > MAX_ATTACHMENT_BYTES:
                LOGGER.warning("Attachment too large (%d bytes) on message %s. Skipping.", len(raw), message_id)
                return None
            return raw
        except ssl.SSLError as e:
            LOGGER.warning("[SSL] Error downloading attachment %s/%s (attempt %d/%d): %s",
                           message_id, attachment_id, i + 1, ATTACH_RETRIES, e)
        except HttpError as e:
            LOGGER.warning("[Gmail Attachment] HttpError on %s/%s (attempt %d/%d): %s",
                           message_id, attachment_id, i + 1, ATTACH_RETRIES, e)
        except Exception as e:
            LOGGER.warning("[Gmail Attachment] Unknown error on %s/%s (attempt %d/%d): %s",
                           message_id, attachment_id, i + 1, ATTACH_RETRIES, e)
        time.sleep(0.8 * (i + 1))
    LOGGER.warning("⚠️ Skipping attachment %s/%s after repeated failures.", message_id, attachment_id)
    return None


def _parse_headers(payload_headers: List[Dict[str, str]]) -> Dict[str, str]:
    def first(name: str) -> str:
        return next((h.get("value", "") for h in payload_headers if h.get("name") == name), "")
    return {
        "subject": first("Subject"),
        "from": first("From"),
        "to": first("To"),
        "date": first("Date"),
        "message_id_header": first("Message-ID"),
    }


def _walk_parts_for_attachments(service, msg_id: str, payload: Dict[str, Any]) -> List[Dict[str, Any]]:
    attachments = []

    def visit(part: Dict[str, Any]):
        filename = part.get("filename")
        mime_type = part.get("mimeType")
        body = part.get("body", {})

        if filename and body.get("attachmentId"):
            try:
                raw = _get_attachment_bytes_with_retries(service, msg_id, body["attachmentId"])
                if raw is not None:
                    attachments.append({
                        "filename": filename,
                        "mimeType": mime_type,
                        "data": raw
                    })
                    del raw
            except Exception as e:
                LOGGER.warning("⚠️ Failed to download attachment %s/%s: %s", msg_id, body.get("attachmentId"), e)

        for child in (part.get("parts") or []):
            visit(child)

    # throttle concurrent attachment fetches to avoid SSL errors
    time.sleep(0.2)
    visit(payload)
    return attachments



def _to_email_dict(msg_data: Dict[str, Any]) -> Dict[str, Any]:
    payload = msg_data.get("payload", {}) or {}
    headers = payload.get("headers", []) or []
    header_map = _parse_headers(headers)

    return {
        "gmail_message_id": msg_data.get("id"),
        "thread_id": msg_data.get("threadId"),
        "internal_date": int(msg_data.get("internalDate", 0)),
        "subject": header_map["subject"] or "",
        "from": header_map["from"] or "",
        "to": header_map["to"] or "",
        "date_header": header_map["date"] or "",
        "message_id_header": header_map["message_id_header"] or "",
        "snippet": msg_data.get("snippet", "") or "",
    }


def _fetch_message_detail_full(service, msg_id: str) -> Optional[Dict[str, Any]]:
    data = _get_message_with_retries(service, msg_id)
    if not data:
        return None
    email = _to_email_dict(data)
    payload = data.get("payload", {}) or {}
    email["attachments"] = _walk_parts_for_attachments(service, msg_id, payload)
    return email


def fetch_recent_emails(limit: int = 5, query: Optional[str] = None,
                        after_internal_date_ms: Optional[int] = None) -> List[Dict[str, Any]]:
    service = get_gmail_service()
    ids = _list_message_ids(service, query=query, max_pages=1)
    ids = ids[: max(0, limit)]

    emails: List[Dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as exe:
        futs = {exe.submit(_fetch_message_detail_full, service, m["id"]): m["id"] for m in ids}
        for fut in as_completed(futs):
            msg_id = futs[fut]
            try:
                e = fut.result()
                if not e:
                    continue
                if after_internal_date_ms and e.get("internal_date", 0) <= after_internal_date_ms:
                    continue
                emails.append(e)
            except Exception as err:
                LOGGER.warning("[Fetch Recent] Error on %s: %s", msg_id, err)

    id_order = [m["id"] for m in ids]
    emails.sort(key=lambda x: id_order.index(x["gmail_message_id"]) if x["gmail_message_id"] in id_order else 9999)
    return emails[:limit]


def fetch_all_emails(max_pages: Optional[int] = None, query: Optional[str] = None,
                     after_internal_date_ms: Optional[int] = None) -> List[Dict[str, Any]]:
    service = get_gmail_service()
    ids = _list_message_ids(service, query=query, max_pages=max_pages)

    emails: List[Dict[str, Any]] = []
    with ThreadPoolExecutor(max_workers=MAX_WORKERS) as exe:
        futs = {exe.submit(_fetch_message_detail_full, service, m["id"]): m["id"] for m in ids}
        for fut in as_completed(futs):
            msg_id = futs[fut]
            try:
                e = fut.result()
                if not e:
                    continue
                if after_internal_date_ms and e.get("internal_date", 0) <= after_internal_date_ms:
                    continue
                emails.append(e)
            except Exception as err:
                LOGGER.warning("[Fetch All] Error on %s: %s", msg_id, err)

    id_order = [m["id"] for m in ids]
    emails.sort(key=lambda x: id_order.index(x["gmail_message_id"]) if x["gmail_message_id"] in id_order else 9999)
    return emails
