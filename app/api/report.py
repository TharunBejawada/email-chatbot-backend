from fastapi import APIRouter, Query
from typing import Optional
from sqlalchemy import select, and_
from app.db.models import Invoice, Vendor, InvoiceStatus
from app.db.db import engine
from sqlalchemy.orm import Session

router = APIRouter()

@router.get("/")
def report(
    status: Optional[str] = Query(None, description="pending|paid|overdue|canceled"),
    vendor: Optional[str] = Query(None),
    due_from: Optional[str] = Query(None),
    due_to: Optional[str] = Query(None)
):
    filters = []
    with Session(engine) as db:
        q = db.query(Invoice, Vendor).join(Vendor, Vendor.id == Invoice.vendor_id)

        if status and status in InvoiceStatus.__members__:
            filters.append(Invoice.status == InvoiceStatus(status))
        if vendor:
            filters.append(Vendor.name.ilike(f"%{vendor}%"))
        if due_from:
            from datetime import datetime
            filters.append(Invoice.due_date >= datetime.strptime(due_from, "%Y-%m-%d").date())
        if due_to:
            from datetime import datetime
            filters.append(Invoice.due_date <= datetime.strptime(due_to, "%Y-%m-%d").date())

        if filters:
            q = q.filter(and_(*filters))

        rows = q.order_by(Invoice.due_date.asc().nulls_last()).limit(1000).all()

        data = []
        for inv, ven in rows:
            data.append({
                "invoice_id": inv.invoice_id,
                "vendor": ven.name,
                "amount": float(inv.amount),
                "currency": inv.currency,
                "issue_date": str(inv.issue_date) if inv.issue_date else None,
                "due_date": str(inv.due_date) if inv.due_date else None,
                "status": inv.status.value,
            })
        return {"count": len(data), "items": data}
