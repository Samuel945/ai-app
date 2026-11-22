from fastapi import FastAPI

from app.core.settings import settings
from app.api import rag_api

app = FastAPI(title=settings.app_name, version="1.0.0")

# 将 RAG 问答面板与全部接口挂载到根路径
app.mount("/", rag_api.app)
