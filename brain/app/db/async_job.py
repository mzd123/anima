"""brain 本轮异步等待落库。申诉是否办完仍以 reality 为准。"""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta
from typing import Any

from app.db.mysql import get_conn

logger = logging.getLogger("brain.async_job")

_OPEN = ("accepted", "working")


def find_open_by_session(session_id: str) -> dict[str, Any] | None:
    if not session_id:
        return None
    try:
        with get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT * FROM async_job
                     WHERE session_id=%s AND status IN ('accepted','working','wait_timeout')
                     ORDER BY id DESC LIMIT 1
                    """,
                    (session_id,),
                )
                return cur.fetchone()
    except Exception as exc:  # noqa: BLE001
        logger.warning("find_open_by_session failed: %s", exc)
        return None


def upsert_job(
    *,
    task_id: str,
    userid: str,
    session_id: str,
    turn_id: str,
    tool_name: str,
    idempotency_key: str,
    status: str,
    wait_seconds: int,
    last_progress: str | None = None,
) -> None:
    deadline = datetime.now() + timedelta(seconds=max(1, wait_seconds))
    try:
        with get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO async_job (
                      task_id, userid, session_id, turn_id, tool_name,
                      idempotency_key, status, last_progress, deadline_at
                    ) VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s)
                    ON DUPLICATE KEY UPDATE
                      task_id=VALUES(task_id),
                      status=VALUES(status),
                      last_progress=VALUES(last_progress),
                      turn_id=VALUES(turn_id),
                      deadline_at=VALUES(deadline_at),
                      error=NULL,
                      updated_at=CURRENT_TIMESTAMP
                    """,
                    (
                        task_id,
                        userid,
                        session_id,
                        turn_id,
                        tool_name,
                        idempotency_key,
                        status,
                        last_progress,
                        deadline,
                    ),
                )
    except Exception as exc:  # noqa: BLE001
        logger.warning("upsert_job failed | task_id=%s | err=%s", task_id, exc)


def update_progress(
    task_id: str,
    *,
    status: str,
    last_progress: str | None = None,
    result: dict[str, Any] | None = None,
    error: str | None = None,
) -> None:
    payload = json.dumps(result, ensure_ascii=False) if result is not None else None
    try:
        with get_conn() as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE async_job
                       SET status=%s,
                           last_progress=%s,
                           result_json=CAST(%s AS JSON),
                           error=%s,
                           updated_at=CURRENT_TIMESTAMP
                     WHERE task_id=%s
                    """,
                    (status, last_progress, payload, error, task_id),
                )
    except Exception as exc:  # noqa: BLE001
        logger.warning("update_progress failed | task_id=%s | err=%s", task_id, exc)


def is_open_status(status: str | None) -> bool:
    return (status or "") in _OPEN
