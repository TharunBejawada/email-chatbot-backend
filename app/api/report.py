
from fastapi import APIRouter

router = APIRouter()

@router.get("/")
def get_report():
    return {"report": "Report generation not implemented yet"}
