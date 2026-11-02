"""MySQL 访问：会话上下文读取 + 问答落库。

表 chat_message：
  - 一轮对话同一 turn_id 写两行（role=user / role=assistant）
  - 拉历史按 user_id + session_id，最近 N 轮（chat_context_turns * 2 行）

Agent._load_history / _persist 只依赖本模块，不直接写 SQL。
"""

from __future__ import annotations

import json
import logging
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Iterator

import pymysql
from pymysql.cursors import DictCursor

from app.core.config import settings

logger = logging.getLogger("brain.db")


@dataclass
class ChatTurnRecord:
    user_id: int
    session_id: str
    turn_id: str
    question: str
    answer: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    total_tokens: int = 0
    latency_ms: int | None = None
    meta: dict[str, Any] | None = None


@contextmanager
def get_conn() -> Iterator[pymysql.connections.Connection]:
    conn = pymysql.connect(
        host=settings.mysql_host,
        port=settings.mysql_port,
        user=settings.mysql_user,
        password=settings.mysql_password,
        database=settings.mysql_database,
        charset="utf8mb4",
        cursorclass=DictCursor,
        autocommit=False,
        connect_timeout=5,
        read_timeout=10,
        write_timeout=10,
    )
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def ping() -> bool:
    try:
        with get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT 1 AS ok")
                row = cur.fetchone()
                return bool(row and row.get("ok") == 1)
    except Exception as exc:  # noqa: BLE001
        logger.warning("mysql ping failed: %s", exc)
        return False


def fetch_session_messages(
    session_id: str,
    user_id: int,
    limit_turns: int | None = None,
) -> list[dict[str, Any]]:
    """按用户+会话拉取最近上下文，时间正序（先 DESC limit 再 reverse）。"""
    turns = limit_turns if limit_turns is not None else settings.chat_context_turns
    limit = max(turns * 2, 2)
    sql = """
        SELECT role, content, model, created_at
        FROM chat_message
        WHERE session_id = %s AND user_id = %s AND role IN ('user', 'assistant')
        ORDER BY id DESC
        LIMIT %s
    """
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (session_id, user_id, limit))
            rows = cur.fetchall() or []
    rows.reverse()
    return rows


def fetch_session_last_activity(session_id: str, user_id: int) -> Any | None:
    """该用户在该问答 session 下最近一条消息时间；无消息返回 None。"""
    sql = """
        SELECT MAX(created_at) AS last_at
        FROM chat_message
        WHERE session_id = %s AND user_id = %s
    """
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (session_id, user_id))
            row = cur.fetchone() or {}
    return row.get("last_at")


def fetch_session_history(
    session_id: str,
    user_id: int,
    *,
    limit: int = 200,
) -> list[dict[str, Any]]:
    """页面回放用：按时间正序拉该 session 全部（有上限）消息。"""
    sql = """
        SELECT role, content, created_at, meta_json
        FROM chat_message
        WHERE session_id = %s AND user_id = %s AND role IN ('user', 'assistant')
        ORDER BY id ASC
        LIMIT %s
    """
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (session_id, user_id, max(limit, 2)))
            return list(cur.fetchall() or [])


def fetch_recent_sessions(
    user_id: int,
    *,
    days: int = 7,
    limit: int = 50,
) -> list[dict[str, Any]]:
    """近 N 天会话列表：每条含 session_id、首条 user 内容、最近活跃时间。"""
    from datetime import datetime, timedelta

    days = max(1, min(int(days), 30))
    since = datetime.now() - timedelta(days=days)
    sql = """
        SELECT
          s.session_id AS session_id,
          s.last_at AS last_at,
          (
            SELECT m.content
            FROM chat_message m
            WHERE m.user_id = %s
              AND m.session_id = s.session_id
              AND m.role = 'user'
            ORDER BY m.id ASC
            LIMIT 1
          ) AS title
        FROM (
          SELECT session_id, MAX(created_at) AS last_at
          FROM chat_message
          WHERE user_id = %s AND created_at >= %s
          GROUP BY session_id
        ) s
        ORDER BY s.last_at DESC
        LIMIT %s
    """
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (user_id, user_id, since, max(limit, 1)))
            return list(cur.fetchall() or [])


def user_owns_session(session_id: str, user_id: int) -> bool:
    sql = """
        SELECT 1 AS ok
        FROM chat_message
        WHERE session_id = %s AND user_id = %s
        LIMIT 1
    """
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (session_id, user_id))
            row = cur.fetchone()
            return bool(row)


def is_chat_session_active(session_id: str, user_id: int) -> bool:
    """无历史可续用；有历史则看最近活跃是否在 TTL 内。"""
    from datetime import datetime, timedelta

    last_at = fetch_session_last_activity(session_id, user_id)
    if last_at is None:
        return True
    ttl = timedelta(minutes=max(settings.chat_session_ttl_minutes, 1))
    now = datetime.now()
    if getattr(last_at, "tzinfo", None) is not None:
        now = datetime.now(tz=last_at.tzinfo)
    return (now - last_at) <= ttl


def is_latest_session_for_user(session_id: str, user_id: int) -> bool:
    """是否为该用户「最后一条」会话（按最近消息时间）。只有这条才允许侧栏续聊。"""
    sid = (session_id or "").strip()
    if not sid:
        return False
    sql = """
        SELECT session_id
        FROM chat_message
        WHERE user_id = %s
        GROUP BY session_id
        ORDER BY MAX(created_at) DESC
        LIMIT 1
    """
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(sql, (user_id,))
            row = cur.fetchone()
            if not row:
                return False
            return str(row.get("session_id") or "") == sid


def save_turn(record: ChatTurnRecord) -> None:
    meta_json = json.dumps(record.meta or {}, ensure_ascii=False)
    sql = """
        INSERT INTO chat_message
          (user_id, session_id, turn_id, role, content, model,
           prompt_tokens, completion_tokens, total_tokens, latency_ms, meta_json)
        VALUES
          (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
    """
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                sql,
                (
                    record.user_id,
                    record.session_id,
                    record.turn_id,
                    "user",
                    record.question,
                    record.model,
                    0,
                    0,
                    0,
                    None,
                    meta_json,
                ),
            )
            cur.execute(
                sql,
                (
                    record.user_id,
                    record.session_id,
                    record.turn_id,
                    "assistant",
                    record.answer,
                    record.model,
                    record.prompt_tokens,
                    record.completion_tokens,
                    record.total_tokens,
                    record.latency_ms,
                    meta_json,
                ),
            )
