"""鉴权依赖（FastAPI Depends ≈ Spring HandlerInterceptor / Filter）。

对话、/me、logout 等路由通过 Depends(get_current_user) 注入当前用户：
  1. 解析 Authorization: Bearer <token>
  2. 查表 auth_token（未过期、未 revoked）
  3. 查表 user（status=1），按 userid（UUID）定位
  4. 返回 {userid, username, display_name, token}

凭证落库而非无状态 JWT，因此 logout 可主动作废。
日志：只打 [鉴权] → in / ← out。
"""

from __future__ import annotations

import logging
from typing import Annotated, Any

from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer

from app.db import tokens as token_db
from app.db import users as user_db

logger = logging.getLogger("brain.api.auth.deps")

# auto_error=False：缺 Header 时由我们抛中文 401，而不是框架默认英文详情
bearer = HTTPBearer(auto_error=False)


def _mask_token(token: str) -> str:
    """日志脱敏：只留前后几位。"""
    if len(token) <= 12:
        return "***"
    return f"{token[:6]}…{token[-4:]}"


def get_current_user(
    creds: Annotated[HTTPAuthorizationCredentials | None, Depends(bearer)],
) -> dict[str, Any]:
    """从 Bearer 解析当前用户；失败抛 401，路由函数体不会执行。"""
    if creds is None or not creds.credentials:
        logger.warning("[鉴权] → in | 缺少 Bearer")
        logger.warning("[鉴权] ← out | fail=未登录")
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="未登录或凭证缺失",
        )

    token = creds.credentials
    logger.info("[鉴权] → in | token=%s", _mask_token(token))

    # 查库：存在 + 未 revoked + 未过期；并刷新 last_used_at
    row = token_db.get_valid_token_row(token)
    if not row:
        logger.warning(
            "[鉴权] ← out | fail=凭证无效或过期 | token=%s",
            _mask_token(token),
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="凭证无效或已过期，请重新登录",
        )

    userid = str(row.get("userid") or "").strip()
    user = user_db.get_by_userid(userid) if userid else None
    if not user or int(user.get("status") or 0) != 1:
        logger.warning(
            "[鉴权] ← out | fail=用户不存在或禁用 | userid=%s",
            userid,
        )
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="用户不存在或已禁用",
        )

    logger.info(
        "[鉴权] ← out | ok | userid=%s username=%s",
        user["userid"],
        user["username"],
    )
    return {
        "userid": str(user["userid"]),
        "username": user["username"],
        "display_name": user.get("display_name") or user["username"],
        # 原串留给 logout 做 revoke（不要只回脱敏值）
        "token": token,
    }
