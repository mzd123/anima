"""brain FastAPI 应用入口。

中间件从外到内（后 add 的更靠外）：
  TraceIdMiddleware  → 绑 X-Trace-Id 到 contextvars
  CORSMiddleware     → 跨域（senses 开发代理 / 浏览器直连）

路由：
  /api/auth/*  登录注册
  /api/chat*   问答（同步 + SSE）
  /health      存活探活
"""

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.auth import router as auth_router
from app.api.chat import router as chat_router
from app.core.config import settings
from app.core.logging import setup_logging
from app.core.middleware import TraceIdMiddleware

setup_logging()

app = FastAPI(title=settings.app_name, version="0.1.0")

# 注意：后 add 更靠外。先 CORS，再 Trace → Trace 包住业务，响应也能带回 X-Trace-Id
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Trace-Id"],  # 浏览器 JS 才能读到响应头里的 TraceId
)
app.add_middleware(TraceIdMiddleware)
app.include_router(auth_router)
app.include_router(chat_router)


@app.on_event("startup")
def on_startup():
    """进程启动：确保开发默认账号 admin 存在。"""
    import logging

    from app.db import users as user_db

    # uvicorn 可能在 import 之后重置 logging；启动时再挂一次控制台+文件
    setup_logging()

    try:
        user_db.ensure_seed_admin()
    except Exception as exc:  # noqa: BLE001
        logging.getLogger("brain").warning("seed admin failed: %s", exc)


@app.get("/health")
def health():
    return {"status": "ok", "service": settings.app_name}
