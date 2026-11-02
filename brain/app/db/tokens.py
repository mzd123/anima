"""服务端登录凭证：落库存储，每次请求查库鉴权。"""

from __future__ import annotations

import logging
import secrets
from datetime import datetime, timedelta
from typing import Any

from app.core.config import settings
from app.db.mysql import get_conn

logger = logging.getLogger("brain.db.tokens")


def issue_token(user_id: int) -> tuple[str, datetime, int]:
    """签发并落库。返回 (token, expires_at, expires_in_seconds)。"""
    token = secrets.token_urlsafe(32)
    expires_in = settings.auth_token_ttl_minutes * 60
    expires_at = datetime.now() + timedelta(seconds=expires_in)
    with get_conn() as conn:
        with conn.cursor() as cur:
            # 可选：同用户旧 token 标记注销，只保留最新
            cur.execute(
                "UPDATE auth_token SET revoked=1 WHERE user_id=%s AND revoked=0",
                (user_id,),
            )
            cur.execute(
                """
                INSERT INTO auth_token (user_id, token, expires_at, revoked)
                VALUES (%s, %s, %s, 0)
                """,
                (user_id, token, expires_at),
            )
    return token, expires_at, expires_in


def get_valid_token_row(token: str) -> dict[str, Any] | None:
    if not token:
        return None
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                SELECT id, user_id, token, expires_at, revoked
                FROM auth_token
                WHERE token=%s
                LIMIT 1
                """,
                (token,),
            )
            row = cur.fetchone()
            if not row:
                return None
            if int(row.get("revoked") or 0) == 1:
                return None
            expires_at = row["expires_at"]
            if isinstance(expires_at, datetime) and expires_at < datetime.now():
                return None
            cur.execute(
                "UPDATE auth_token SET last_used_at=NOW() WHERE id=%s",
                (row["id"],),
            )
            return row


def revoke_token(token: str) -> None:
    if not token:
        return
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "UPDATE auth_token SET revoked=1 WHERE token=%s AND revoked=0",
                (token,),
            )
