
from fastapi import APIRouter

router = APIRouter()

@router.post("/query")
def query_chatbot(query: str):
    return {"answer": f"Chatbot logic not implemented yet. Query was: {query}"}
