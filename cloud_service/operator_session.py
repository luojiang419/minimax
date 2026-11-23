"""同源运营网页的独立 HttpOnly 会话；桌面端继续使用各自的刷新令牌。"""
from urllib.parse import urlsplit

from fastapi import Depends, HTTPException, Request
from fastapi.responses import JSONResponse
from sqlalchemy import select

from .db import SessionToken, User
from .security import rotate_refresh, token_digest

COOKIE = "minimax_operator_session"
COOKIE_PATH = "/admin/session"


def install_operator_sessions(app, db, login, login_model, secret):
    def check_origin(request: Request):
        origin = urlsplit(request.headers.get("origin", ""))
        if (origin.scheme not in {"http", "https"} or origin.netloc != request.headers.get("host")
                or origin.path or origin.query or origin.fragment):
            raise HTTPException(403, "请通过同源管理网页操作")
        if origin.scheme != "https" and origin.hostname not in {"127.0.0.1", "localhost", "testserver"}:
            raise HTTPException(403, "远程管理网页必须使用 HTTPS")
        return origin.scheme == "https"

    def response(tokens, secure):
        refresh = tokens.pop("refresh_token")
        result = JSONResponse({**tokens, "refresh_token": "cookie"}, headers={"Cache-Control": "no-store"})
        result.set_cookie(COOKIE, refresh, max_age=30 * 86400, path=COOKIE_PATH,
                          secure=secure, httponly=True, samesite="strict")
        return result

    # 保持 Login 的真实模型注解，避免动态注解被 FastAPI 当作 query 参数。
    def browser_login(request: Request, body, session=Depends(db)):
        secure = check_origin(request)
        owner = session.scalar(select(User).where(User.name == body.username.strip()))
        if not owner or owner.role != "admin":
            raise HTTPException(401, "管理员账号或密码错误")
        return response(login(body, session), secure)

    browser_login.__annotations__["body"] = login_model
    app.post(COOKIE_PATH + "/login")(browser_login)

    @app.post(COOKIE_PATH + "/refresh")
    def browser_refresh(request: Request, session=Depends(db)):
        secure = check_origin(request)
        token = request.cookies.get(COOKIE, "")
        owner = session.scalar(select(User).join(SessionToken).where(
            SessionToken.token_hash == token_digest(token), User.role == "admin"))
        tokens = rotate_refresh(session, token, secret) if owner else None
        if not tokens:
            # 失败响应不清 Cookie，防止旧请求迟到覆盖其他标签页的新会话。
            raise HTTPException(401, "管理登录已过期，请重新登录")
        session.commit()
        return response(tokens, secure)

    @app.post(COOKIE_PATH + "/logout")
    def browser_logout(request: Request, session=Depends(db)):
        secure = check_origin(request)
        row = session.scalar(select(SessionToken).where(
            SessionToken.token_hash == token_digest(request.cookies.get(COOKIE, ""))).with_for_update())
        if row:
            row.revoked = True
            session.commit()
        result = JSONResponse({"ok": True}, headers={"Cache-Control": "no-store"})
        result.delete_cookie(COOKIE, path=COOKIE_PATH, secure=secure, httponly=True, samesite="strict")
        return result
