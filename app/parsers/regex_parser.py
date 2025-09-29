# app/parsers/regex_parser.py
import re
from .base_parser import BaseParser

INV_RE = re.compile(r"(?i)\b(?:invoice\s*#?|inv[\s\-#:]*)\s*([A-Z0-9\-\_/]{3,})")
CUR_RE = re.compile(r"(₹|Rs\.?|INR|\$|USD)")
DATE_GENERIC = re.compile(r"(\d{1,2}[/-]\d{1,2}[/-]\d{2,4}|[A-Za-z]{3,9}\s+\d{1,2},\s*\d{4})")
STATUS_RE = re.compile(r"(?i)\b(paid|unpaid|pending|overdue|canceled)\b")

class RegexParser(BaseParser):
    def parse(self, content: str, metadata: dict = None) -> dict:
        vendor_name = (metadata.get("from", "").split("<")[0].strip()) if metadata else None

        invoice_id = None
        m = INV_RE.search(content)
        if m: invoice_id = m.group(1).strip()

        amount = None
        m2 = re.search(r"(?:order total|total|amount)\s*[:\-]?\s*\$?\s*([\d,]+(?:\.\d{1,2})?)", content, re.IGNORECASE)
        if m2: amount = m2.group(1)

        currency = None
        m3 = CUR_RE.search(content)
        if m3:
            sym = m3.group(1)
            currency = "INR" if sym in ("₹", "Rs.", "Rs", "INR") else "USD"

        issue_date = None
        m4 = DATE_GENERIC.search(content)
        if m4: issue_date = m4.group(1)

        due_date = None
        m5 = re.search(r"(?i)(due date|pay by|due by)\s*[:\-]?\s*"+DATE_GENERIC.pattern, content)
        if m5:
            due_date = m5.group(2)

        status = None
        m6 = STATUS_RE.search(content)
        if m6: status = m6.group(1).lower()

        return {
            "invoice_id": invoice_id,
            "vendor_name": vendor_name,
            "amount": amount,
            "currency": currency,
            "issue_date": issue_date,
            "due_date": due_date,
            "status": status or "pending",
        }
