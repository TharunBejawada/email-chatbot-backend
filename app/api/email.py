
from fastapi import APIRouter

router = APIRouter()

@router.get("/fetch")
def fetch_emails():
    return {"message": "Email fetching not implemented yet"}
