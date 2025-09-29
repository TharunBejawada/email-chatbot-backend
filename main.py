from dotenv import load_dotenv
load_dotenv()
from fastapi import FastAPI

from app.db import init_db
from app.api import email, report, chatbot

app = FastAPI()

# Routers
app.include_router(email.router, prefix="/email", tags=["Email"])
app.include_router(report.router, prefix="/report", tags=["Report"])
app.include_router(chatbot.router, prefix="/chatbot", tags=["Chatbot"])

@app.get("/")
def health_check():
    return {"status": "ok"}
