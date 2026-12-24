import sqlite3
from contextlib import contextmanager
from datetime import datetime
import content_repo

DB_PATH = content_repo.ROOT / "platform.db"


def init_db():
    DB_PATH.parent.mkdir(exist_ok=True, parents=True)
    with _cursor() as conn:
        _ensure_users_table(conn)
        conn.execute("""
        CREATE TABLE IF NOT EXISTS api_tokens (
            id          TEXT PRIMARY KEY,
            username    TEXT NOT NULL,
            token_hash  TEXT NOT NULL UNIQUE,
            label       TEXT NOT NULL DEFAULT '',
            created_at  TEXT NOT NULL,
            last_used_at TEXT,
            revoked     INTEGER NOT NULL DEFAULT 0
        );
        """)
    import knowledge_schema
    import wiki_transaction

    with _cursor() as conn:
        knowledge_schema.migrate(conn)
        wiki_transaction.recover_if_pending(conn)
    import library
    with _cursor() as conn:
        library.migrate(conn)


def _now():
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def _conn():
    """每次操作开一条新连接。FastAPI 的多线程下，用完即关最省心。"""
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    return conn


@contextmanager
def _cursor():
    """写法糖：with _cursor() as conn: ...  正常退出自动 commit，异常自动回滚关闭。"""
    conn = _conn()
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def get_user_role(username):

    try:
        with _cursor() as conn:
            row = conn.execute(
                "SELECT role FROM users WHERE username = ?", (username,)
            ).fetchone()
    except sqlite3.OperationalError:
        return None
    return row["role"] if row else None


def _make_password_hash(password: str, salt: str) -> str:
    import hashlib

    return hashlib.pbkdf2_hmac(
        "sha256", password.encode(), salt.encode(), 600_000
    ).hex()


def _ensure_users_table(conn) -> None:
    conn.execute(
        "CREATE TABLE IF NOT EXISTS users ("
        "username TEXT PRIMARY KEY, salt TEXT NOT NULL,"
        "password_hash TEXT NOT NULL, role TEXT NOT NULL DEFAULT 'user')"
    )


def verify_user_password(username: str, password: str) -> dict | None:
    """校验平台账号口令；通过返回 {'username','role'}，否则 None。

    DSH 先用它换令牌（POST /auth/login），之后所有调用都带令牌。
    用户不存在与密码错误返回同一个 None —— 不给出可枚举的差异。
    """
    import hmac

    username = (username or "").strip()
    if not username or not password:
        return None
    with _cursor() as conn:
        row = conn.execute(
            "SELECT salt, password_hash, role FROM users WHERE username=? AND username NOT IN (SELECT username FROM disabled_accounts)", (username,)
        ).fetchone()
    if not row:
        return None
    if not hmac.compare_digest(
        row["password_hash"], _make_password_hash(password, row["salt"])
    ):
        return None
    return {"username": username, "role": row["role"]}


# ---------------- DSH / API 身份令牌 ----------------


def _hash_api_token(token: str) -> str:
    import hashlib

    return hashlib.sha256((token or "").encode("utf-8")).hexdigest()


def issue_api_token(username: str, label: str = "dsh") -> dict:
    """给平台用户签发一个长期令牌（只存 hash，明文只返回一次）。"""
    import secrets
    import uuid

    username = (username or "").strip()
    if not username:
        raise ValueError("username is required")
    token = "dsh_" + secrets.token_urlsafe(32)
    token_id = "tok_" + uuid.uuid4().hex[:12]
    with _cursor() as conn:
        conn.execute("BEGIN IMMEDIATE")
        if conn.execute("SELECT 1 FROM disabled_accounts WHERE username=?", (username,)).fetchone():
            from fastapi import HTTPException
            raise HTTPException(403, "账号已停用")
        conn.execute(
            "INSERT INTO api_tokens(id,username,token_hash,label,created_at,last_used_at,revoked)"
            " VALUES(?,?,?,?,?,?,0)",
            (token_id, username, _hash_api_token(token), label or "dsh", _now(), None),
        )
    return {
        "id": token_id,
        "username": username,
        "label": label or "dsh",
        "token": token,
        "created_at": _now(),
    }


def resolve_api_token(token: str) -> dict | None:
    """令牌 → 平台身份（用户名 + users.role）；无效/吊销返回 None。"""
    if not token:
        return None
    with _cursor() as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS api_tokens ("
            "id TEXT PRIMARY KEY, username TEXT NOT NULL, token_hash TEXT NOT NULL UNIQUE,"
            "label TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL,"
            "last_used_at TEXT, revoked INTEGER NOT NULL DEFAULT 0)"
        )
        row = conn.execute(
            "SELECT id, username FROM api_tokens WHERE token_hash=? AND revoked=0 AND username NOT IN (SELECT username FROM disabled_accounts)",
            (_hash_api_token(token),),
        ).fetchone()
        if not row:
            return None
        conn.execute(
            "UPDATE api_tokens SET last_used_at=? WHERE id=?", (_now(), row["id"])
        )
    role = get_user_role(row["username"])
    return {"username": row["username"], "role": role or "user", "token_id": row["id"]}


def list_api_tokens(username: str = "") -> list[dict]:
    with _cursor() as conn:
        conn.execute(
            "CREATE TABLE IF NOT EXISTS api_tokens ("
            "id TEXT PRIMARY KEY, username TEXT NOT NULL, token_hash TEXT NOT NULL UNIQUE,"
            "label TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL,"
            "last_used_at TEXT, revoked INTEGER NOT NULL DEFAULT 0)"
        )
        if username:
            rows = conn.execute(
                "SELECT id,username,label,created_at,last_used_at,revoked FROM api_tokens"
                " WHERE username=? ORDER BY created_at DESC",
                (username,),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT id,username,label,created_at,last_used_at,revoked FROM api_tokens"
                " ORDER BY created_at DESC"
            ).fetchall()
    return [dict(r) for r in rows]


def revoke_api_token(token_id: str) -> bool:
    with _cursor() as conn:
        cur = conn.execute("UPDATE api_tokens SET revoked=1 WHERE id=?", (token_id,))
    return cur.rowcount > 0
