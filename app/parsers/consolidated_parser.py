# app/parsers/consolidated_parser.py
import re
import hashlib
from slugify import slugify
from typing import Dict, Tuple

from .regex_parser import RegexParser
from .openai_parser import OpenAIParser

AMOUNT_RE = re.compile(r"(?i)(?:order total|total|amount)\s*[:\-]?\s*\$?\s*([\d,]+(?:\.\d{1,2})?)")
ACCOUNT_RE = re.compile(r"(?i)\baccount\s*:\s*([A-Z0-9\-]+)")
DATE_RE = re.compile(r"(?:(Mon|Tue|Wed|Thu|Fri|Sat|Sun)\s+)?([A-Za-z]{3,9})\s+(\d{1,2}),\s*(\d{4})")
DELIVERY_RE = re.compile(r"(?i)\bdelivery\s*:\s*([A-Za-z]{3,9}\s+\d{1,2},\s*\d{4})")
VENDOR_FIRSTLINE_RE = re.compile(r"^[A-Z0-9&.,'()\-\s]{6,}$", re.MULTILINE)

MONTHS = {
    'jan': '01','feb': '02','mar': '03','apr': '04','may': '05','jun': '06',
    'jul': '07','aug': '08','sep': '09','oct': '10','nov': '11','dec': '12'
}

def _norm_date_like(s: str | None) -> str | None:
    if not s: return None
    m = DATE_RE.search(s)
    if not m: return None
    mon, day, year = m.group(2), m.group(3), m.group(4)
    mon_num = MONTHS.get(mon[:3].lower())
    if not mon_num: return None
    try:
        d = int(day)
        return f"{year}-{mon_num}-{d:02d}"
    except Exception:
        return None

def _derive_invoice_id(vendor: str | None, account: str | None, issue_date: str | None, amount: str | None) -> str:
    """
    Deterministic synthetic invoice id:
    vendorSlug-account-yyyymmdd-amountCents  (missing parts replaced with hash suffix)
    """
    vslug = slugify(vendor or "unknown")[:24] or "unknown"
    acct = (account or "na").replace(" ", "")
    ymd = issue_date.replace("-", "") if issue_date else "00000000"
    cents = ""
    try:
        cents = str(int(round(float((amount or "0").replace(",", "")) * 100)))
    except Exception:
        cents = "0"
    base = f"{vslug}-{acct}-{ymd}-{cents}"
    if "na" in acct or ymd == "00000000":
        h = hashlib.sha256(f"{vendor}|{account}|{issue_date}|{amount}".encode("utf-8")).hexdigest()[:8]
        base = f"{base}-{h}"
    return base

def _pick(first, second):
    return first if first not in (None, "", "None") else second

def consolidated_extract(
    *,
    parser_type: str,
    email_meta: Dict,
    body_text: str,
    attachment_texts: list[str]
) -> Tuple[Dict, Dict]:
    """
    Returns (standard_fields, metadata_extra)
    standard_fields keys: invoice_id, vendor_name, amount, currency, issue_date, due_date, status
    metadata_extra: arbitrary extra fields (account_number, delivery_date, items_count, etc.)
    """
    # 1) Combine sources
    merged_text = " \n".join([body_text] + [t for t in attachment_texts if t])

    # 2) First pass: quick regex
    regex_parser = RegexParser()
    r = regex_parser.parse(merged_text, metadata=email_meta) or {}

    vendor_name = r.get("vendor_name") or _guess_vendor_from_header(merged_text) or _guess_vendor_from_sender(email_meta.get("from"))
    amount = r.get("amount")
    due_date = r.get("due_date")
    issue_date = r.get("issue_date")  # (regex parser may not fill this; we’ll try below)
    currency = r.get("currency") or _infer_currency(amount)
    status = r.get("status") or "pending"
    invoice_id = r.get("invoice_id")

    # 3) Extract extra fields via regex directly on merged text
    account_match = ACCOUNT_RE.search(merged_text)
    account_number = account_match.group(1) if account_match else None

    amt_match = AMOUNT_RE.search(merged_text) if not amount else None
    if amt_match:
        amount = amount or amt_match.group(1)

    # dates
    if not issue_date:
        # try to normalize header-like dates (e.g., "Wed Feb 12, 2025")
        header_date = _norm_date_like(merged_text)
        issue_date = issue_date or header_date

    delivery_match = DELIVERY_RE.search(merged_text)
    delivery_date = _norm_date_like(delivery_match.group(1)) if delivery_match else None

    # 4) If OpenAI selected, do a second pass to fill gaps
    if parser_type == "openai":
        ai_parser = OpenAIParser()
        ai = ai_parser.parse(merged_text, metadata=email_meta) or {}
        vendor_name = _pick(vendor_name, ai.get("vendor_name"))
        amount = _pick(amount, ai.get("amount"))
        currency = _pick(currency, ai.get("currency"))
        issue_date = _pick(issue_date, ai.get("issue_date"))
        due_date = _pick(due_date, ai.get("due_date"))
        status = _pick(status, ai.get("status"))
        invoice_id = _pick(invoice_id, ai.get("invoice_id"))

    # 5) Generate invoice_id if still missing
    if not invoice_id:
        invoice_id = _derive_invoice_id(vendor_name, account_number, issue_date or delivery_date, amount)

    # 6) Metadata bag for anything extra/future-proofing
    metadata_extra = {
        "account_number": account_number,
        "delivery_date": delivery_date,
        # add more vendor-specific fields here when needed
    }

    standard = {
        "invoice_id": invoice_id,
        "vendor_name": vendor_name,
        "amount": amount,
        "currency": currency or "USD",
        "issue_date": issue_date,
        "due_date": due_date,
        "status": status or "pending",
    }
    return standard, metadata_extra

def _infer_currency(amount: str | None) -> str | None:
    if not amount:
        return None
    if "₹" in amount or "INR" in amount:
        return "INR"
    if "$" in amount:
        return "USD"
    return None

def _guess_vendor_from_sender(sender: str | None) -> str | None:
    if not sender:
        return None
    if "<" in sender and ">" in sender:
        sender = sender.split("<")[0].strip()
    if "@" in sender:
        return sender.split("@")[0]
    return sender

def _guess_vendor_from_header(text: str) -> str | None:
    # use first all-caps-ish line as vendor name
    m = VENDOR_FIRSTLINE_RE.search(text)
    if m:
        line = m.group(0).strip()
        # filter out generic lines
        if "INVOICE" in line and len(line) < 10:
            return None
        return line.title()
    return None
