"""brain 日志：控制台 + 磁盘滚动文件；格式含 TraceId。"""

from __future__ import annotations

import logging
import sys
from logging.handlers import RotatingFileHandler
from pathlib import Path

from app.core.trace import TraceIdFilter


def _brain_root() -> Path:
    # app/core/logging.py → brain/
    return Path(__file__).resolve().parents[2]


def setup_logging(level: str = "INFO") -> None:
    log_dir = _brain_root() / "logs"
    log_dir.mkdir(parents=True, exist_ok=True)
    log_file = log_dir / "brain.log"

    # 与 limbs logback 对齐：时间 | level | traceId | logger | msg
    fmt = logging.Formatter(
        fmt="%(asctime)s | %(levelname)-7s | %(trace_id)s | %(name)s | %(message)s",
        datefmt="%Y-%m-%d %H:%M:%S",
    )
    trace_filter = TraceIdFilter()
    root = logging.getLogger()
    root.setLevel(level)

    # 避免重复挂载同名 handler（uvicorn reload / 启动钩子会多次调用）
    existing = {getattr(h, "anima_handler_id", None) for h in root.handlers}

    if "console" not in existing:
        # stderr：Windows + Cursor 终端对子进程 stdout 捕获不稳定
        console = logging.StreamHandler(sys.stderr)
        console.setLevel(level)
        console.setFormatter(fmt)
        console.addFilter(trace_filter)
        console.anima_handler_id = "console"  # type: ignore[attr-defined]
        root.addHandler(console)

    if "file" not in existing:
        file_handler = RotatingFileHandler(
            log_file,
            maxBytes=10 * 1024 * 1024,
            backupCount=5,
            encoding="utf-8",
        )
        file_handler.setLevel(level)
        file_handler.setFormatter(fmt)
        file_handler.addFilter(trace_filter)
        file_handler.anima_handler_id = "file"  # type: ignore[attr-defined]
        root.addHandler(file_handler)

    # 根 logger 也挂一份，防止第三方 logger 绕过 handler filter 时缺字段
    # （Formatter 需要 %(trace_id)s，Filter 保证有默认值）
    if not any(isinstance(f, TraceIdFilter) for f in root.filters):
        root.addFilter(TraceIdFilter())

    for name in ("httpx", "httpx2", "httpcore", "openai", "openai._base_client", "watchfiles", "uvicorn.access"):
        logging.getLogger(name).setLevel(logging.WARNING)
