from fastapi import FastAPI
from app.core.settings import settings

app = FastAPI(title=settings.app_name)

@app.get("/health")
def health():
    return {
        "ok": True,
        "app_name": settings.app_name,
        "env": settings.app_env,
    }

@app.get("/")
def root():
    return {
        "message": "multimodal-rag-platform is running",
    }