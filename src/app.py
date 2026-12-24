import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from fastapi import FastAPI, Header, HTTPException, Depends
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
import db
import knowledge_api
import device_pairing
import market_api
import library_wiki
import quality
import desk_admin
import market_review
import library_catalog
import team_skills
import skill_assessment
import skill_trials
import skill_governance
import quality_center
import skill_improvements
import skill_datasets
import space_ipd
import space_review
import assistants
import resource_discovery
import resource_catalog
import environment_resources
import library_maintenance
import work_files
import threading
from contextlib import asynccontextmanager

@asynccontextmanager
async def lifespan(app):
    import learning
    resource_discovery.warmup()
    stop = threading.Event()
    worker = threading.Thread(target=learning.run, args=(stop,), daemon=True)
    worker.start()
    maintenance = library_maintenance.start(stop)
    try:
        yield
    finally:
        stop.set()
        worker.join(timeout=3)
        for thread in maintenance:
            thread.join(timeout=2)


app = FastAPI(title="Supercoder", lifespan=lifespan)


def authenticated(authorization: str = Header(default="")):
    if not db.resolve_api_token(_bearer(authorization)):
        raise HTTPException(401, "请先登录")


app.include_router(knowledge_api.router, dependencies=[Depends(authenticated)])
app.include_router(market_api.router, dependencies=[Depends(authenticated)])
app.include_router(device_pairing.router)
app.include_router(quality.router)
app.include_router(desk_admin.router)
app.include_router(market_review.router)
app.include_router(team_skills.router)
app.include_router(skill_assessment.router)
app.include_router(skill_trials.router)
app.include_router(skill_governance.router)
app.include_router(quality_center.router)
app.include_router(skill_improvements.router)
app.include_router(skill_datasets.router)
app.include_router(space_ipd.router)
app.include_router(space_review.router)
app.include_router(assistants.router)
app.include_router(resource_discovery.router)
app.include_router(resource_catalog.router)
app.include_router(environment_resources.router)
app.include_router(library_catalog.router)
app.include_router(library_wiki.router)
app.include_router(work_files.router)


def mount_web():
    dist = Path(__file__).resolve().parents[1] / "web" / "dist"
    if dist.exists():
        app.mount("/", StaticFiles(directory=dist, html=True))


@app.exception_handler(knowledge_api.pk.RevisionConflict)
async def revision_conflict(request, exc):
    from fastapi.responses import JSONResponse

    return JSONResponse(
        status_code=409, content={"detail": str(exc), "conflict": exc.payload}
    )


# ---------------- 身份绑定（DSH Team Project ↔ 平台身份） ----------------


class TokenIssue(BaseModel):
    username: str
    label: str = "dsh"
    operator: str = ""


class LoginBody(BaseModel):
    username: str
    password: str
    label: str = "dsh-login"


_FAILED_LOGINS: dict[str, list[float]] = {}  # username -> 最近失败时间戳
LOGIN_MAX_FAILS = 5
LOGIN_LOCK_SECONDS = 60


def _login_throttled(username: str) -> bool:
    now = time.time()
    recent = [
        t for t in _FAILED_LOGINS.get(username, []) if now - t < LOGIN_LOCK_SECONDS
    ]
    _FAILED_LOGINS[username] = recent
    return len(recent) >= LOGIN_MAX_FAILS


@app.post("/auth/login")
def auth_login(body: LoginBody):
    """DSH 用平台账号口令换一个令牌。

    口令只在服务端校验；令牌只存 hash、明文只返回一次。
    同一账号 60 秒内连续失败 5 次会被挡一会儿，避免在线暴力猜口令。
    """
    username = (body.username or "").strip()
    if _login_throttled(username):
        raise HTTPException(
            status_code=429, detail="too many failed logins, try again later"
        )
    identity = db.verify_user_password(username, body.password)
    if not identity:
        _FAILED_LOGINS.setdefault(username, []).append(time.time())
        raise HTTPException(status_code=401, detail="invalid username or password")
    _FAILED_LOGINS.pop(username, None)
    issued = db.issue_api_token(identity["username"], body.label or "dsh-login")
    issued["role"] = identity["role"]
    return issued


def _bearer(authorization: str) -> str:
    text = (authorization or "").strip()
    if text.lower().startswith("bearer "):
        return text[7:].strip()
    return text


@app.get("/auth/whoami")
def auth_whoami(authorization: str = Header(default="")):
    """用 DSH 绑定的令牌换取平台身份（用户名 + 角色）。"""
    identity = db.resolve_api_token(_bearer(authorization))
    if not identity:
        raise HTTPException(status_code=401, detail="invalid or revoked token")
    return identity


@app.post("/auth/tokens")
def issue_token(body: TokenIssue, authorization: str = Header(default="")):
    """管理员给平台用户签发 DSH 令牌；明文只返回一次。"""
    if (db.resolve_api_token(_bearer(authorization)) or {}).get("role") != "admin":
        raise HTTPException(status_code=403, detail="only admin can issue tokens")
    if not db.get_user_role(body.username):
        raise HTTPException(
            status_code=400, detail=f"unknown platform user: {body.username}"
        )
    return db.issue_api_token(body.username, body.label or "dsh")


@app.get("/auth/tokens")
def list_tokens(operator: str = "", authorization: str = Header(default="")):
    if (db.resolve_api_token(_bearer(authorization)) or {}).get("role") != "admin":
        raise HTTPException(status_code=403, detail="only admin can list tokens")
    return db.list_api_tokens()


@app.post("/auth/tokens/{token_id}/revoke")
def revoke_token(
    token_id: str, operator: str = "", authorization: str = Header(default="")
):
    if (db.resolve_api_token(_bearer(authorization)) or {}).get("role") != "admin":
        raise HTTPException(status_code=403, detail="only admin can revoke tokens")
    if not db.revoke_api_token(token_id):
        raise HTTPException(status_code=404, detail="token not found")
    return {"status": "revoked", "token_id": token_id}


@app.post("/auth/logout")
def logout(authorization: str = Header(default="")):
    user = auth_whoami(authorization)
    return {"revoked": db.revoke_api_token(user["token_id"])}
