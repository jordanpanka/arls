import logging
import os

from fastapi import FastAPI
from app.routers import chat_router
from app.routers import file_router
from app.routers import metrics_router

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s %(levelname)s %(name)s: %(message)s",
)

app = FastAPI(title="AI Service")

@app.get("/health")
def health():
    return {"status": "ok"}

app.include_router(chat_router.router)
app.include_router(file_router.router)
app.include_router(metrics_router.router)