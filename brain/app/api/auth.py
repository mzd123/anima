"""登录 / 注册 / 退出。

登录成功：
  1. 校验用户名密码
  2. 签发随机 token，写入 auth_token 表（可主动 revoke）
  3. 返回 access_token + expires_in + user，前端存 localStorage

之后每次对话请求带 Authorization: Bearer <token>，
由 deps.get_current_user 查同一张表鉴权（那里打 [鉴权] 进出日志）。
"""

from fastapi import APIRouter, Depends, HTTPException, status
from pydantic import BaseModel, Field

from app.api.deps import get_current_user
from app.db import tokens as token_db
from app.db import users as user_db

router = APIRouter(prefix="/api/auth", tags=["auth"])


class LoginRequest(BaseModel):
    username: str = Field(..., min_length=1, max_length=64)
    password: str = Field(..., min_length=1, max_length=128)


class RegisterRequest(BaseModel):
    username: str = Field(..., min_length=3, max_length=64)
    password: str = Field(..., min_length=6, max_length=128)
    display_name: str | None = Field(default=None, max_length=64)


class AuthUser(BaseModel):
    userid: str
    username: str
    display_name: str


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_in: int  # 秒；前端用来算本地过期时间
    user: AuthUser


def _issue_response(user: dict) -> TokenResponse:
    """签发落库凭证并组装登录响应。"""
    token, _expires_at, expires_in = token_db.issue_token(str(user["userid"]))
    return TokenResponse(
        access_token=token,
        expires_in=expires_in,
        user=AuthUser(
            userid=str(user["userid"]),
            username=user["username"],
            display_name=user.get("display_name") or user["username"],
        ),
    )


@router.post("/register", response_model=TokenResponse)
def register(req: RegisterRequest) -> TokenResponse:
    if user_db.get_by_username(req.username):
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="用户名已存在")
    user = user_db.create_user(req.username, req.password, req.display_name)
    return _issue_response(user)


@router.post("/login", response_model=TokenResponse)
def login(req: LoginRequest) -> TokenResponse:
    user = user_db.authenticate(req.username, req.password)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="用户名或密码错误",
        )
    return _issue_response(user)


@router.get("/me", response_model=AuthUser)
def me(user=Depends(get_current_user)) -> AuthUser:
    """探测当前凭证是否仍有效。"""
    return AuthUser(
        userid=user["userid"],
        username=user["username"],
        display_name=user["display_name"],
    )


@router.post("/logout")
def logout(user=Depends(get_current_user)) -> dict:
    """服务端 revoke + 前端清 localStorage（前端 logout() 里也会清）。"""
    token_db.revoke_token(user.get("token") or "")
    return {"ok": True}
