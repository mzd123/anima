"""用户表访问。"""

from __future__ import annotations

import logging
from typing import Any

from app.core.security import hash_password, verify_password
from app.db.mysql import get_conn

logger = logging.getLogger("brain.db.users")


def get_by_username(username: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, username, password_hash, display_name, status FROM user WHERE username=%s LIMIT 1",
                (username,),
            )
            return cur.fetchone()


def get_by_id(user_id: int) -> dict[str, Any] | None:
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT id, username, display_name, status FROM user WHERE id=%s LIMIT 1",
                (user_id,),
            )
            return cur.fetchone()


def create_user(username: str, password: str, display_name: str | None = None) -> dict[str, Any]:
    pwd = hash_password(password)
    with get_conn() as conn:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO user (username, password_hash, display_name, status)
                VALUES (%s, %s, %s, 1)
                """,
                (username, pwd, display_name or username),
            )
            user_id = cur.lastrowid
    user = get_by_id(int(user_id))
    if not user:
        raise RuntimeError("create user failed")
    return user


def authenticate(username: str, password: str) -> dict[str, Any] | None:
    user = get_by_username(username)
    if not user or int(user.get("status") or 0) != 1:
        return None
    if not verify_password(password, user["password_hash"]):
        return None
    return {
        "id": int(user["id"]),
        "username": user["username"],
        "display_name": user.get("display_name") or user["username"],
    }


def ensure_seed_admin() -> None:
    """开发默认账号 admin / admin123。"""
    if get_by_username("admin"):
        return
    create_user("admin", "admin123", "管理员")
