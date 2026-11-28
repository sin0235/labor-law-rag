"""Tầng cơ sở dữ liệu SQLite bền vững cho người dùng, phiên đăng nhập, hội thoại và bộ nhớ đệm QA.

Ưu tiên tổ chức dữ liệu chuẩn hóa (WAL mode, khóa ngoại CASCADE, chỉ mục tìm kiếm và thời gian),
cô lập dữ liệu theo `user_id` (chống IDOR) và không thêm phụ thuộc ngoài thư viện chuẩn `sqlite3`.
"""

from __future__ import annotations

import json
import sqlite3
import threading
import time
from datetime import UTC, datetime
from pathlib import Path
from uuid import uuid4

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS users (
    id TEXT PRIMARY KEY,
    google_sub TEXT NOT NULL UNIQUE,
    email TEXT NOT NULL,
    email_verified INTEGER NOT NULL DEFAULT 1,
    name TEXT NOT NULL,
    avatar_url TEXT NOT NULL DEFAULT '',
    role TEXT NOT NULL DEFAULT 'user' CHECK(role IN ('user', 'admin')),
    created_at TEXT NOT NULL,
    last_login_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_users_email ON users (email);

CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    csrf_token TEXT NOT NULL,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    revoked_at REAL,
    user_agent TEXT NOT NULL DEFAULT '',
    ip_address TEXT NOT NULL DEFAULT ''
);

CREATE INDEX IF NOT EXISTS idx_sessions_user ON sessions (user_id, expires_at);

CREATE TABLE IF NOT EXISTS oauth_states (
    state TEXT PRIMARY KEY,
    code_verifier TEXT NOT NULL,
    nonce TEXT NOT NULL,
    next_path TEXT NOT NULL DEFAULT '/#chat',
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_oauth_states_expires ON oauth_states (expires_at);

CREATE TABLE IF NOT EXISTS email_tokens (
    id TEXT PRIMARY KEY,
    user_id TEXT NOT NULL REFERENCES users(id) ON DELETE CASCADE,
    purpose TEXT NOT NULL CHECK(purpose IN ('verify_email', 'reset_password')),
    token_hash TEXT NOT NULL UNIQUE,
    code_hash TEXT NOT NULL,
    attempts INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL,
    used_at REAL
);

CREATE INDEX IF NOT EXISTS idx_email_tokens_user_purpose
    ON email_tokens (user_id, purpose, expires_at);

CREATE TABLE IF NOT EXISTS conversations (
    id TEXT PRIMARY KEY,
    user_id TEXT REFERENCES users(id) ON DELETE CASCADE,
    title TEXT NOT NULL,
    title_source TEXT NOT NULL DEFAULT 'initial'
        CHECK(title_source IN ('initial', 'llm', 'user')),
    draft TEXT NOT NULL DEFAULT '',
    pinned INTEGER NOT NULL DEFAULT 0,
    context_summary TEXT NOT NULL DEFAULT '',
    compacted_seq INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_conversations_order
    ON conversations (pinned DESC, updated_at DESC);

CREATE TABLE IF NOT EXISTS messages (
    id TEXT PRIMARY KEY,
    conversation_id TEXT NOT NULL
        REFERENCES conversations(id) ON DELETE CASCADE,
    seq INTEGER NOT NULL,
    role TEXT NOT NULL CHECK(role IN ('user', 'assistant')),
    text TEXT,
    payload_json TEXT,
    result_json TEXT,
    thinking_json TEXT,
    created_at TEXT NOT NULL
);

CREATE UNIQUE INDEX IF NOT EXISTS idx_messages_conv_seq
    ON messages (conversation_id, seq);

CREATE TABLE IF NOT EXISTS qa_cache (
    cache_key TEXT PRIMARY KEY,
    question_norm TEXT NOT NULL,
    system TEXT NOT NULL,
    model_profile TEXT NOT NULL,
    response_json TEXT NOT NULL,
    meta_json TEXT NOT NULL,
    hit_count INTEGER NOT NULL DEFAULT 0,
    created_at REAL NOT NULL,
    expires_at REAL NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_qa_cache_expires
    ON qa_cache (expires_at);
"""


def _now_iso() -> str:
    return datetime.now(UTC).isoformat()


def _json_dumps(value: object) -> str | None:
    if value is None:
        return None
    return json.dumps(value, ensure_ascii=False, allow_nan=False)


def _json_loads(raw: str | None) -> object:
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return None


class LexiDatabase:
    """Kho lưu trữ SQLite thread-safe cho cuộc trò chuyện, tin nhắn và cache QA."""

    def __init__(self, db_path: str | Path, *, max_cache_entries: int = 512):
        self.db_path = Path(db_path).resolve()
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.max_cache_entries = max(16, int(max_cache_entries))
        self._lock = threading.RLock()
        self._conn = sqlite3.connect(str(self.db_path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        with self._lock:
            self._conn.execute("PRAGMA journal_mode=WAL")
            self._conn.execute("PRAGMA synchronous=NORMAL")
            self._conn.execute("PRAGMA foreign_keys=ON")
            self._conn.execute("PRAGMA busy_timeout=5000")
            self._conn.executescript(_SCHEMA_SQL)
            self._ensure_migrations()
            self._conn.commit()

    def _ensure_migrations(self) -> None:
        """Bổ sung cột mới cho bảng SQLite cũ mà không làm mất dữ liệu lịch sử."""
        cols = {
            row["name"] for row in self._conn.execute("PRAGMA table_info(conversations)").fetchall()
        }
        if "context_summary" not in cols:
            self._conn.execute(
                "ALTER TABLE conversations ADD COLUMN context_summary TEXT NOT NULL DEFAULT ''"
            )
        if "compacted_seq" not in cols:
            self._conn.execute(
                "ALTER TABLE conversations ADD COLUMN compacted_seq INTEGER NOT NULL DEFAULT 0"
            )
        if "user_id" not in cols:
            self._conn.execute(
                "ALTER TABLE conversations ADD COLUMN user_id TEXT REFERENCES users(id) ON DELETE CASCADE"
            )
        self._conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_conversations_user_order ON conversations (user_id, pinned DESC, updated_at DESC)"
        )
        user_cols = {
            row["name"] for row in self._conn.execute("PRAGMA table_info(users)").fetchall()
        }
        if "username" not in user_cols:
            self._conn.execute("ALTER TABLE users ADD COLUMN username TEXT")
        if "password_hash" not in user_cols:
            self._conn.execute(
                "ALTER TABLE users ADD COLUMN password_hash TEXT NOT NULL DEFAULT ''"
            )
        if "auth_provider" not in user_cols:
            self._conn.execute(
                "ALTER TABLE users ADD COLUMN auth_provider TEXT NOT NULL DEFAULT 'google'"
            )
        self._conn.execute(
            """
            CREATE UNIQUE INDEX IF NOT EXISTS idx_users_username_unique
                ON users (username)
                WHERE username IS NOT NULL AND username != ''
            """
        )

    def close(self) -> None:
        with self._lock:
            self._conn.close()

    def stats(self) -> dict:
        with self._lock:
            conv_count = int(self._conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0])
            msg_count = int(self._conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0])
            now = time.time()
            cache_count = int(
                self._conn.execute(
                    "SELECT COUNT(*) FROM qa_cache WHERE expires_at > ?", (now,)
                ).fetchone()[0]
            )
            return {
                "conversations": conv_count,
                "messages": msg_count,
                "cache_entries": cache_count,
            }

    # --- Quản lý người dùng & phiên đăng nhập ---

    def upsert_google_user(
        self,
        *,
        google_sub: str,
        email: str,
        email_verified: bool,
        name: str,
        avatar_url: str = "",
        admin_emails: frozenset[str] | set[str] | None = None,
    ) -> dict:
        """Tạo mới hoặc cập nhật thông tin người dùng đăng nhập qua Google; tự gán role admin cho email mặc định."""
        from labor_law_rag.api.auth import DEFAULT_ADMIN_EMAILS

        if not email_verified:
            raise ValueError("Email Google chưa được xác minh.")
        now = _now_iso()
        clean_email = email.strip().casefold()
        clean_name = (name or clean_email).strip()[:120]
        clean_avatar = (avatar_url or "").strip()[:512]
        effective_admins = (
            DEFAULT_ADMIN_EMAILS | {e.strip().casefold() for e in admin_emails if e}
            if admin_emails is not None
            else DEFAULT_ADMIN_EMAILS
        )
        is_default_admin = clean_email in effective_admins
        with self._lock:
            row = self._conn.execute(
                "SELECT id, google_sub, role, password_hash FROM users WHERE google_sub = ?",
                (google_sub,),
            ).fetchone()
            if row is None:
                # Tự liên kết tài khoản đăng ký bằng Email/Password trùng địa chỉ email
                row = self._conn.execute(
                    "SELECT id, google_sub, role, password_hash FROM users WHERE email = ? COLLATE NOCASE",
                    (clean_email,),
                ).fetchone()
            if row is None:
                user_id = f"usr_{uuid4().hex[:24]}"
                initial_role = "admin" if is_default_admin else "user"
                self._conn.execute(
                    """
                    INSERT INTO users (
                        id, google_sub, email, email_verified, name, avatar_url, role,
                        auth_provider, created_at, last_login_at
                    )
                    VALUES (?, ?, ?, ?, ?, ?, ?, 'google', ?, ?)
                    """,
                    (
                        user_id,
                        google_sub,
                        clean_email,
                        1 if email_verified else 0,
                        clean_name,
                        clean_avatar,
                        initial_role,
                        now,
                        now,
                    ),
                )
            else:
                user_id = str(row["id"])
                next_role = "admin" if is_default_admin else str(row["role"] or "user")
                password_hash = row["password_hash"]
                if next_role == "admin" and row["google_sub"].startswith("local:"):
                    # Phiên và mật khẩu cũ có thể có trước khi xác minh chủ sở hữu email quản trị.
                    password_hash = ""
                    now_ts = time.time()
                    self._conn.execute(
                        "UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
                        (now_ts, user_id),
                    )
                    self._conn.execute(
                        "UPDATE email_tokens SET used_at = ? WHERE user_id = ? AND used_at IS NULL",
                        (now_ts, user_id),
                    )
                has_password = bool((password_hash or "").strip())
                next_provider = "hybrid" if has_password else "google"
                self._conn.execute(
                    """
                    UPDATE users
                    SET google_sub = ?, email = ?, email_verified = ?, name = ?, avatar_url = ?,
                        role = ?, password_hash = ?, auth_provider = ?, last_login_at = ?
                    WHERE id = ?
                    """,
                    (
                        google_sub,
                        clean_email,
                        1 if email_verified else 0,
                        clean_name,
                        clean_avatar,
                        next_role,
                        password_hash,
                        next_provider,
                        now,
                        user_id,
                    ),
                )
            self._conn.commit()
            user_row = self._conn.execute(
                """
                SELECT id, google_sub, username, email, email_verified, name, avatar_url,
                       role, auth_provider, created_at, last_login_at
                FROM users WHERE id = ?
                """,
                (user_id,),
            ).fetchone()
        return self._row_to_user(user_row)

    def create_local_user(
        self,
        *,
        username: str,
        email: str,
        password_hash: str,
        name: str = "",
        email_verified: bool = False,
    ) -> dict:
        """Tạo tài khoản đăng ký bằng Username + Email + Password."""
        now = _now_iso()
        clean_username = username.strip().casefold()
        clean_email = email.strip().casefold()
        clean_name = (name or clean_username).strip()[:120]
        user_id = f"usr_{uuid4().hex[:24]}"
        local_sub = f"local:{user_id}"

        with self._lock:
            existing_email = self._conn.execute(
                "SELECT id, google_sub, password_hash FROM users WHERE email = ? COLLATE NOCASE",
                (clean_email,),
            ).fetchone()
            if existing_email is not None:
                if (existing_email["password_hash"] or "").strip():
                    raise ValueError("Địa chỉ email này đã được đăng ký.")
                raise ValueError(
                    "Email này đã liên kết với tài khoản Google. Vui lòng đăng nhập bằng Google hoặc bấm Quên mật khẩu để đặt mật khẩu riêng."
                )
            existing_user = self._conn.execute(
                "SELECT id FROM users WHERE username = ? COLLATE NOCASE",
                (clean_username,),
            ).fetchone()
            if existing_user is not None:
                raise ValueError("Tên đăng nhập này đã được sử dụng.")

            self._conn.execute(
                """
                INSERT INTO users (
                    id, google_sub, username, email, email_verified, name, avatar_url,
                    role, password_hash, auth_provider, created_at, last_login_at
                )
                VALUES (?, ?, ?, ?, ?, ?, '', 'user', ?, 'local', ?, ?)
                """,
                (
                    user_id,
                    local_sub,
                    clean_username,
                    clean_email,
                    1 if email_verified else 0,
                    clean_name,
                    password_hash,
                    now,
                    now,
                ),
            )
            self._conn.commit()
            user_row = self._conn.execute(
                """
                SELECT id, google_sub, username, email, email_verified, name, avatar_url,
                       role, auth_provider, created_at, last_login_at
                FROM users WHERE id = ?
                """,
                (user_id,),
            ).fetchone()
        return self._row_to_user(user_row)

    def get_user_by_identifier(self, identifier: str) -> dict | None:
        """Tìm user theo email hoặc username (kèm password_hash phục vụ xác thực nội bộ)."""
        cleaned = (identifier or "").strip().casefold()
        if not cleaned:
            return None
        with self._lock:
            row = self._conn.execute(
                """
                SELECT id, google_sub, username, email, email_verified, name, avatar_url,
                       role, password_hash, auth_provider, created_at, last_login_at
                FROM users
                WHERE email = ? COLLATE NOCASE OR username = ? COLLATE NOCASE
                LIMIT 1
                """,
                (cleaned, cleaned),
            ).fetchone()
        if row is None:
            return None
        user = self._row_to_user(row)
        user["password_hash"] = str(row["password_hash"] or "")
        return user

    def get_user_by_id(self, user_id: str) -> dict | None:
        if not user_id:
            return None
        with self._lock:
            row = self._conn.execute(
                """
                SELECT id, google_sub, username, email, email_verified, name, avatar_url,
                       role, auth_provider, created_at, last_login_at
                FROM users WHERE id = ?
                """,
                (user_id,),
            ).fetchone()
        return self._row_to_user(row) if row is not None else None

    def touch_user_login(self, user_id: str) -> None:
        now = _now_iso()
        with self._lock:
            self._conn.execute("UPDATE users SET last_login_at = ? WHERE id = ?", (now, user_id))
            self._conn.commit()

    def mark_email_verified(self, user_id: str) -> dict | None:
        with self._lock:
            self._conn.execute(
                "UPDATE users SET email_verified = 1 WHERE id = ?",
                (user_id,),
            )
            self._conn.commit()
        return self.get_user_by_id(user_id)

    def update_user_password(
        self,
        user_id: str,
        password_hash: str,
        *,
        mark_verified: bool = True,
        revoke_sessions: bool = True,
    ) -> dict | None:
        """Cập nhật mật khẩu mới và tự động thu hồi toàn bộ phiên cũ để đảm bảo an toàn."""
        now_ts = time.time()
        with self._lock:
            row = self._conn.execute(
                "SELECT google_sub FROM users WHERE id = ?", (user_id,)
            ).fetchone()
            if row is None:
                return None
            is_google_linked = not str(row["google_sub"] or "").startswith("local:")
            next_provider = "hybrid" if is_google_linked else "local"
            self._conn.execute(
                """
                UPDATE users
                SET password_hash = ?,
                    auth_provider = ?,
                    email_verified = CASE WHEN ? = 1 THEN 1 ELSE email_verified END
                WHERE id = ?
                """,
                (password_hash, next_provider, 1 if mark_verified else 0, user_id),
            )
            if revoke_sessions:
                self._conn.execute(
                    "UPDATE sessions SET revoked_at = ? WHERE user_id = ? AND revoked_at IS NULL",
                    (now_ts, user_id),
                )
            self._conn.commit()
        return self.get_user_by_id(user_id)

    def create_email_token(
        self,
        *,
        user_id: str,
        purpose: str,
        token_hash: str,
        code_hash: str,
        ttl_seconds: int = 900,
    ) -> str:
        """Tạo mã xác thực email / đặt lại mật khẩu 1 lần (vô hiệu hóa mã cũ cùng mục đích)."""
        if purpose not in {"verify_email", "reset_password"}:
            raise ValueError("purpose không hợp lệ")
        token_id = f"etk_{uuid4().hex[:24]}"
        now = time.time()
        expires_at = now + max(60, int(ttl_seconds))
        with self._lock:
            self._conn.execute("DELETE FROM email_tokens WHERE expires_at <= ?", (now,))
            self._conn.execute(
                """
                UPDATE email_tokens
                SET used_at = ?
                WHERE user_id = ? AND purpose = ? AND used_at IS NULL
                """,
                (now, user_id, purpose),
            )
            self._conn.execute(
                """
                INSERT INTO email_tokens (
                    id, user_id, purpose, token_hash, code_hash, attempts, created_at, expires_at, used_at
                )
                VALUES (?, ?, ?, ?, ?, 0, ?, ?, NULL)
                """,
                (token_id, user_id, purpose, token_hash, code_hash, now, expires_at),
            )
            self._conn.commit()
        return token_id

    def consume_email_token_by_hash(self, *, purpose: str, token_hash: str) -> str | None:
        """Tiêu thụ token từ link email (dùng đúng 1 lần); trả về `user_id` nếu hợp lệ."""
        if not token_hash:
            return None
        now = time.time()
        with self._lock:
            row = self._conn.execute(
                """
                SELECT id, user_id, expires_at, used_at
                FROM email_tokens
                WHERE purpose = ? AND token_hash = ?
                """,
                (purpose, token_hash),
            ).fetchone()
            if row is None or row["used_at"] is not None or float(row["expires_at"]) <= now:
                return None
            self._conn.execute("UPDATE email_tokens SET used_at = ? WHERE id = ?", (now, row["id"]))
            self._conn.commit()
            return str(row["user_id"])

    def consume_email_token_by_code(
        self,
        *,
        user_id: str,
        purpose: str,
        code_hash: str,
        max_attempts: int = 5,
    ) -> tuple[bool, str]:
        """Xác thực mã OTP 6 số (tối đa `max_attempts` lần thử sai trước khi hủy mã)."""
        import hmac as _hmac

        now = time.time()
        with self._lock:
            row = self._conn.execute(
                """
                SELECT id, code_hash, attempts, expires_at
                FROM email_tokens
                WHERE user_id = ? AND purpose = ? AND used_at IS NULL
                ORDER BY created_at DESC
                LIMIT 1
                """,
                (user_id, purpose),
            ).fetchone()
            if row is None or float(row["expires_at"]) <= now:
                return (
                    False,
                    "Mã xác thực đã hết hạn hoặc không tồn tại. Vui lòng yêu cầu gửi mã mới.",
                )
            if int(row["attempts"]) >= max_attempts:
                self._conn.execute(
                    "UPDATE email_tokens SET used_at = ? WHERE id = ?", (now, row["id"])
                )
                self._conn.commit()
                return False, "Bạn đã nhập sai mã quá số lần cho phép. Vui lòng yêu cầu gửi mã mới."
            if not _hmac.compare_digest(str(row["code_hash"]), code_hash):
                next_attempts = int(row["attempts"]) + 1
                if next_attempts >= max_attempts:
                    self._conn.execute(
                        "UPDATE email_tokens SET attempts = ?, used_at = ? WHERE id = ?",
                        (next_attempts, now, row["id"]),
                    )
                else:
                    self._conn.execute(
                        "UPDATE email_tokens SET attempts = ? WHERE id = ?",
                        (next_attempts, row["id"]),
                    )
                self._conn.commit()
                return False, "Mã xác thực không chính xác."
            self._conn.execute("UPDATE email_tokens SET used_at = ? WHERE id = ?", (now, row["id"]))
            self._conn.commit()
            return True, "ok"

    # --- Quản trị hệ thống (Admin Dashboard) ---

    def list_users(self, *, q: str = "", limit: int = 200) -> list[dict]:
        """Liệt kê toàn bộ tài khoản người dùng kèm số cuộc trò chuyện và phiên hoạt động."""
        limit = max(1, min(int(limit), 500))
        term = (q or "").strip()
        now = time.time()
        with self._lock:
            if term:
                like = f"%{term}%"
                rows = self._conn.execute(
                    """
                    SELECT u.id, u.google_sub, u.username, u.email, u.email_verified, u.name, u.avatar_url,
                           u.role, u.auth_provider, u.created_at, u.last_login_at,
                           (SELECT COUNT(*) FROM conversations c WHERE c.user_id = u.id) AS conversation_count,
                           (SELECT COUNT(*) FROM sessions s WHERE s.user_id = u.id AND s.revoked_at IS NULL AND s.expires_at > ?) AS active_sessions
                    FROM users u
                    WHERE u.email LIKE ? COLLATE NOCASE
                       OR u.name LIKE ? COLLATE NOCASE
                       OR COALESCE(u.username, '') LIKE ? COLLATE NOCASE
                    ORDER BY CASE WHEN u.role = 'admin' THEN 0 ELSE 1 END, u.last_login_at DESC
                    LIMIT ?
                    """,
                    (now, like, like, like, limit),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    """
                    SELECT u.id, u.google_sub, u.username, u.email, u.email_verified, u.name, u.avatar_url,
                           u.role, u.auth_provider, u.created_at, u.last_login_at,
                           (SELECT COUNT(*) FROM conversations c WHERE c.user_id = u.id) AS conversation_count,
                           (SELECT COUNT(*) FROM sessions s WHERE s.user_id = u.id AND s.revoked_at IS NULL AND s.expires_at > ?) AS active_sessions
                    FROM users u
                    ORDER BY CASE WHEN u.role = 'admin' THEN 0 ELSE 1 END, u.last_login_at DESC
                    LIMIT ?
                    """,
                    (now, limit),
                ).fetchall()
        out: list[dict] = []
        for row in rows:
            item = self._row_to_user(row)
            item["conversation_count"] = int(row["conversation_count"] or 0)
            item["active_sessions"] = int(row["active_sessions"] or 0)
            out.append(item)
        return out

    def update_user_role(
        self,
        user_id: str,
        role: str,
        *,
        protected_emails: frozenset[str] | set[str] | None = None,
    ) -> dict | None:
        """Cập nhật vai trò ('user' | 'admin') cho tài khoản; không cho hạ quyền email admin mặc định."""
        from labor_law_rag.api.auth import DEFAULT_ADMIN_EMAILS

        if role not in {"user", "admin"}:
            raise ValueError("role phải là 'user' hoặc 'admin'")
        protected = (
            DEFAULT_ADMIN_EMAILS | {e.strip().casefold() for e in protected_emails if e}
            if protected_emails is not None
            else DEFAULT_ADMIN_EMAILS
        )
        with self._lock:
            row = self._conn.execute(
                "SELECT id, email, role FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
            if row is None:
                return None
            if role != "admin" and str(row["email"] or "").strip().casefold() in protected:
                raise PermissionError("Không thể hạ quyền tài khoản quản trị mặc định.")
            self._conn.execute("UPDATE users SET role = ? WHERE id = ?", (role, user_id))
            self._conn.commit()
            updated = self._conn.execute(
                "SELECT id, google_sub, email, email_verified, name, avatar_url, role, created_at, last_login_at FROM users WHERE id = ?",
                (user_id,),
            ).fetchone()
        return self._row_to_user(updated)

    def admin_overview(self) -> dict:
        """Tổng hợp chỉ số hệ thống, phân bố trạng thái Guardrails và chuỗi thời gian 14 ngày gần nhất."""
        now = time.time()
        with self._lock:
            users_total = int(self._conn.execute("SELECT COUNT(*) FROM users").fetchone()[0])
            admins_total = int(
                self._conn.execute("SELECT COUNT(*) FROM users WHERE role = 'admin'").fetchone()[0]
            )
            active_sessions = int(
                self._conn.execute(
                    "SELECT COUNT(*) FROM sessions WHERE revoked_at IS NULL AND expires_at > ?",
                    (now,),
                ).fetchone()[0]
            )
            convs_total = int(
                self._conn.execute("SELECT COUNT(*) FROM conversations").fetchone()[0]
            )
            msgs_total = int(self._conn.execute("SELECT COUNT(*) FROM messages").fetchone()[0])
            cache_valid = int(
                self._conn.execute(
                    "SELECT COUNT(*) FROM qa_cache WHERE expires_at > ?", (now,)
                ).fetchone()[0]
            )
            cache_hits = int(
                self._conn.execute(
                    "SELECT COALESCE(SUM(hit_count), 0) FROM qa_cache WHERE expires_at > ?", (now,)
                ).fetchone()[0]
            )
            assistant_rows = self._conn.execute(
                "SELECT result_json, created_at FROM messages WHERE role = 'assistant' ORDER BY created_at ASC"
            ).fetchall()

        status_counts: dict[str, int] = {
            "ANSWERED": 0,
            "PARTIAL": 0,
            "OUT_OF_SCOPE": 0,
            "BLOCKED_UNSAFE": 0,
            "OTHER": 0,
        }
        daily_map: dict[str, dict[str, int]] = {}
        for row in assistant_rows:
            res = _json_loads(row["result_json"])
            st = str(res.get("status") or "OTHER").upper() if isinstance(res, dict) else "OTHER"
            bucket_key = st if st in status_counts else "OTHER"
            status_counts[bucket_key] += 1
            day = str(row["created_at"] or "")[:10]
            if len(day) == 10:
                slot = daily_map.setdefault(day, {"answered": 0, "blocked": 0, "out_of_scope": 0})
                if bucket_key in {"ANSWERED", "PARTIAL"}:
                    slot["answered"] += 1
                elif bucket_key == "BLOCKED_UNSAFE":
                    slot["blocked"] += 1
                elif bucket_key == "OUT_OF_SCOPE":
                    slot["out_of_scope"] += 1

        daily_series = [{"date": day, **counts} for day, counts in sorted(daily_map.items())[-14:]]
        return {
            "counts": {
                "users": users_total,
                "admins": admins_total,
                "active_sessions": active_sessions,
                "conversations": convs_total,
                "messages": msgs_total,
                "cache_entries": cache_valid,
                "cache_hits": cache_hits,
                "guardrail_blocked": status_counts["BLOCKED_UNSAFE"],
                "out_of_scope": status_counts["OUT_OF_SCOPE"],
                "answered_total": status_counts["ANSWERED"] + status_counts["PARTIAL"],
            },
            "status_breakdown": [
                {"status": key, "count": val} for key, val in status_counts.items()
            ],
            "daily_activity": daily_series,
        }

    def list_all_conversations_admin(
        self, *, q: str = "", status_filter: str = "", limit: int = 100
    ) -> list[dict]:
        """Liệt kê cuộc trò chuyện toàn hệ thống cho admin kèm email chủ sở hữu và trạng thái cuối."""
        limit = max(1, min(int(limit), 300))
        term = (q or "").strip()
        want_status = (status_filter or "").strip().upper()
        with self._lock:
            if term:
                like = f"%{term}%"
                rows = self._conn.execute(
                    """
                    SELECT c.id, c.title, c.title_source, c.draft, c.pinned, c.user_id,
                           c.context_summary, c.compacted_seq, c.created_at, c.updated_at,
                           u.email AS user_email, u.name AS user_name,
                           (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) AS message_count,
                           (SELECT m.result_json FROM messages m WHERE m.conversation_id = c.id AND m.role = 'assistant' ORDER BY m.seq DESC LIMIT 1) AS last_result_json
                    FROM conversations c
                    LEFT JOIN users u ON u.id = c.user_id
                    WHERE c.title LIKE ? COLLATE NOCASE
                       OR u.email LIKE ? COLLATE NOCASE
                       OR EXISTS (
                           SELECT 1 FROM messages m
                           WHERE m.conversation_id = c.id AND m.text LIKE ? COLLATE NOCASE
                       )
                    ORDER BY c.updated_at DESC
                    LIMIT ?
                    """,
                    (like, like, like, limit),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    """
                    SELECT c.id, c.title, c.title_source, c.draft, c.pinned, c.user_id,
                           c.context_summary, c.compacted_seq, c.created_at, c.updated_at,
                           u.email AS user_email, u.name AS user_name,
                           (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) AS message_count,
                           (SELECT m.result_json FROM messages m WHERE m.conversation_id = c.id AND m.role = 'assistant' ORDER BY m.seq DESC LIMIT 1) AS last_result_json
                    FROM conversations c
                    LEFT JOIN users u ON u.id = c.user_id
                    ORDER BY c.updated_at DESC
                    LIMIT ?
                    """,
                    (limit,),
                ).fetchall()
        items: list[dict] = []
        for row in rows:
            last_res = _json_loads(row["last_result_json"])
            last_status = (
                str(last_res.get("status") or "").upper() if isinstance(last_res, dict) else ""
            )
            last_rule = (
                str((last_res.get("guardrail") or {}).get("rule_id") or "")
                if isinstance(last_res, dict) and isinstance(last_res.get("guardrail"), dict)
                else ""
            )
            if want_status and last_status != want_status:
                continue
            summary = self._row_to_conversation_summary(row)
            summary["user_email"] = row["user_email"] or "Ẩn danh / Local"
            summary["user_name"] = row["user_name"] or ""
            summary["last_status"] = last_status or "PENDING"
            summary["last_guardrail_rule"] = last_rule
            summary["has_compact_summary"] = bool(row["context_summary"])
            summary["compacted_seq"] = int(row["compacted_seq"] or 0)
            items.append(summary)
        return items

    def clear_qa_cache(self) -> int:
        """Xóa toàn bộ bộ nhớ đệm QA SQLite; trả về số mục đã xóa."""
        with self._lock:
            cur = self._conn.execute("DELETE FROM qa_cache")
            self._conn.commit()
            return int(cur.rowcount or 0)

    def create_session(
        self,
        user_id: str,
        *,
        ttl_seconds: int = 7 * 24 * 3600,
        user_agent: str = "",
        ip_address: str = "",
    ) -> dict:
        """Khởi tạo phiên đăng nhập mới kèm CSRF token riêng cho phiên."""
        import secrets

        session_id = f"ses_{secrets.token_urlsafe(24)}"
        csrf_token = secrets.token_urlsafe(24)
        now = time.time()
        expires_at = now + max(300, int(ttl_seconds))
        with self._lock:
            self._conn.execute(
                "DELETE FROM sessions WHERE expires_at <= ? OR (revoked_at IS NOT NULL AND revoked_at <= ?)",
                (now, now - 86400.0),
            )
            self._conn.execute(
                """
                INSERT INTO sessions (
                    id, user_id, csrf_token, created_at, expires_at, revoked_at, user_agent, ip_address
                )
                VALUES (?, ?, ?, ?, ?, NULL, ?, ?)
                """,
                (
                    session_id,
                    user_id,
                    csrf_token,
                    now,
                    expires_at,
                    (user_agent or "")[:240],
                    (ip_address or "")[:64],
                ),
            )
            self._conn.commit()
        return {
            "session_id": session_id,
            "user_id": user_id,
            "csrf_token": csrf_token,
            "expires_at": expires_at,
        }

    def get_session(
        self, session_id: str, *, admin_emails: frozenset[str] = frozenset()
    ) -> dict | None:
        """Lấy thông tin phiên và user nếu phiên còn hạn và chưa bị thu hồi."""
        from labor_law_rag.api.auth import DEFAULT_ADMIN_EMAILS

        if not session_id:
            return None
        now = time.time()
        with self._lock:
            row = self._conn.execute(
                """
                SELECT s.id AS session_id, s.user_id, s.csrf_token, s.expires_at, s.revoked_at,
                       u.google_sub, u.username, u.email, u.email_verified, u.name, u.avatar_url,
                       u.role, u.auth_provider
                FROM sessions s
                JOIN users u ON u.id = s.user_id
                WHERE s.id = ?
                """,
                (session_id,),
            ).fetchone()
            if row is None:
                return None
            if row["revoked_at"] is not None or float(row["expires_at"]) <= now:
                return None
            if row["google_sub"].startswith("local:") and row["email"] in (
                DEFAULT_ADMIN_EMAILS | admin_emails
            ):
                return None
        return {
            "session_id": row["session_id"],
            "user_id": row["user_id"],
            "csrf_token": row["csrf_token"],
            "expires_at": float(row["expires_at"]),
            "user": {
                "id": row["user_id"],
                "username": row["username"] or "",
                "email": row["email"],
                "email_verified": bool(row["email_verified"]),
                "name": row["name"],
                "avatar_url": row["avatar_url"],
                "role": row["role"],
                "auth_provider": row["auth_provider"] or "google",
            },
        }

    def revoke_session(self, session_id: str) -> bool:
        """Thu hồi phiên đăng nhập khi người dùng đăng xuất."""
        if not session_id:
            return False
        now = time.time()
        with self._lock:
            cursor = self._conn.execute(
                "UPDATE sessions SET revoked_at = ? WHERE id = ? AND revoked_at IS NULL",
                (now, session_id),
            )
            self._conn.commit()
            return cursor.rowcount > 0

    def list_user_sessions(
        self, user_id: str, *, current_session_id: str | None = None
    ) -> list[dict]:
        """Liệt kê các phiên đăng nhập đang hoạt động (chưa hết hạn, chưa thu hồi) của user."""
        now = time.time()
        with self._lock:
            rows = self._conn.execute(
                """
                SELECT id, created_at, expires_at, user_agent, ip_address
                FROM sessions
                WHERE user_id = ? AND revoked_at IS NULL AND expires_at > ?
                ORDER BY created_at DESC
                """,
                (user_id, now),
            ).fetchall()
        return [
            {
                "id": row["id"],
                "created_at": float(row["created_at"]),
                "expires_at": float(row["expires_at"]),
                "user_agent": row["user_agent"] or "",
                "ip_address": row["ip_address"] or "",
                "is_current": bool(current_session_id and row["id"] == current_session_id),
            }
            for row in rows
        ]

    def revoke_user_session(self, user_id: str, session_id: str) -> bool:
        """Thu hồi một phiên cụ thể thuộc sở hữu của user."""
        if not user_id or not session_id:
            return False
        now = time.time()
        with self._lock:
            cursor = self._conn.execute(
                """
                UPDATE sessions
                SET revoked_at = ?
                WHERE id = ? AND user_id = ? AND revoked_at IS NULL
                """,
                (now, session_id, user_id),
            )
            self._conn.commit()
            return cursor.rowcount > 0

    def revoke_other_sessions(self, user_id: str, current_session_id: str) -> int:
        """Thu hồi toàn bộ phiên khác của user, giữ lại phiên hiện tại."""
        if not user_id or not current_session_id:
            return 0
        now = time.time()
        with self._lock:
            cursor = self._conn.execute(
                """
                UPDATE sessions
                SET revoked_at = ?
                WHERE user_id = ? AND id != ? AND revoked_at IS NULL
                """,
                (now, user_id, current_session_id),
            )
            self._conn.commit()
            return int(cursor.rowcount)

    def get_user_stats(self, user_id: str) -> dict[str, int]:
        """Thống kê số cuộc trò chuyện, đoạn đã ghim và tổng số tin nhắn của user."""
        with self._lock:
            conv_row = self._conn.execute(
                """
                SELECT COUNT(*) AS total,
                       COALESCE(SUM(CASE WHEN pinned = 1 THEN 1 ELSE 0 END), 0) AS pinned
                FROM conversations
                WHERE user_id = ?
                """,
                (user_id,),
            ).fetchone()
            msg_row = self._conn.execute(
                """
                SELECT COUNT(*) AS total
                FROM messages m
                JOIN conversations c ON c.id = m.conversation_id
                WHERE c.user_id = ?
                """,
                (user_id,),
            ).fetchone()
        return {
            "conversations": int(conv_row["total"] or 0),
            "pinned": int(conv_row["pinned"] or 0),
            "messages": int(msg_row["total"] or 0),
        }

    def delete_all_conversations(self, *, user_id: str | None = None) -> int:
        """Xóa toàn bộ cuộc trò chuyện (cô lập theo user_id nếu có)."""
        with self._lock:
            if user_id is not None:
                cursor = self._conn.execute(
                    "DELETE FROM conversations WHERE user_id = ?", (user_id,)
                )
            else:
                cursor = self._conn.execute("DELETE FROM conversations WHERE user_id IS NULL")
            self._conn.commit()
            return int(cursor.rowcount)

    def export_conversations(self, *, user_id: str | None = None, limit: int = 200) -> list[dict]:
        """Xuất đầy đủ cuộc trò chuyện và tin nhắn thuộc user."""
        summaries = self.list_conversations(limit=limit, user_id=user_id)
        exported: list[dict] = []
        for item in summaries:
            full = self.get_conversation(item["id"], user_id=user_id)
            if full is not None:
                exported.append(full)
        return exported

    def create_oauth_state(
        self,
        *,
        state: str,
        code_verifier: str,
        nonce: str,
        next_path: str = "/#chat",
        ttl_seconds: int = 600,
    ) -> None:
        """Lưu state OAuth ngắn hạn (dùng 1 lần) để chống CSRF và replay."""
        now = time.time()
        expires_at = now + max(60, int(ttl_seconds))
        with self._lock:
            self._conn.execute("DELETE FROM oauth_states WHERE expires_at <= ?", (now,))
            self._conn.execute(
                """
                INSERT INTO oauth_states (state, code_verifier, nonce, next_path, created_at, expires_at)
                VALUES (?, ?, ?, ?, ?, ?)
                """,
                (state, code_verifier, nonce, next_path, now, expires_at),
            )
            self._conn.commit()

    def consume_oauth_state(self, state: str) -> dict | None:
        """Đọc và xóa ngay state OAuth (one-time use) nếu còn hạn."""
        if not state:
            return None
        now = time.time()
        with self._lock:
            row = self._conn.execute(
                "SELECT state, code_verifier, nonce, next_path, expires_at FROM oauth_states WHERE state = ?",
                (state,),
            ).fetchone()
            if row is not None:
                self._conn.execute("DELETE FROM oauth_states WHERE state = ?", (state,))
                self._conn.commit()
            if row is None or float(row["expires_at"]) <= now:
                return None
            return {
                "state": row["state"],
                "code_verifier": row["code_verifier"],
                "nonce": row["nonce"],
                "next_path": row["next_path"],
            }

    @staticmethod
    def _row_to_user(row: sqlite3.Row) -> dict:
        keys = set(row.keys())
        return {
            "id": row["id"],
            "google_sub": row["google_sub"],
            "username": (row["username"] or "") if "username" in keys else "",
            "email": row["email"],
            "email_verified": bool(row["email_verified"]),
            "name": row["name"],
            "avatar_url": row["avatar_url"],
            "role": row["role"],
            "auth_provider": (row["auth_provider"] or "google")
            if "auth_provider" in keys
            else "google",
            "created_at": row["created_at"],
            "last_login_at": row["last_login_at"],
        }

    # --- Quản lý cuộc trò chuyện ---

    def list_conversations(
        self,
        *,
        q: str = "",
        limit: int = 100,
        user_id: str | None = None,
    ) -> list[dict]:
        """Liệt kê cuộc trò chuyện của tài khoản hoặc phiên khách."""
        limit = max(1, min(int(limit), 500))
        term = (q or "").strip()
        with self._lock:
            if term:
                like = f"%{term}%"
                rows = self._conn.execute(
                    """
                    SELECT c.id, c.title, c.title_source, c.draft, c.pinned,
                           c.created_at, c.updated_at,
                           (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) AS message_count
                    FROM conversations c
                    WHERE c.user_id IS ?
                      AND (
                          c.title LIKE ? COLLATE NOCASE
                          OR EXISTS (
                              SELECT 1 FROM messages m
                              WHERE m.conversation_id = c.id
                                AND (m.text LIKE ? COLLATE NOCASE OR m.result_json LIKE ? COLLATE NOCASE)
                          )
                      )
                    ORDER BY c.pinned DESC, c.updated_at DESC
                    LIMIT ?
                    """,
                    (user_id, like, like, like, limit),
                ).fetchall()
            else:
                rows = self._conn.execute(
                    """
                    SELECT c.id, c.title, c.title_source, c.draft, c.pinned,
                           c.created_at, c.updated_at,
                           (SELECT COUNT(*) FROM messages m WHERE m.conversation_id = c.id) AS message_count
                    FROM conversations c
                    WHERE c.user_id IS ?
                    ORDER BY c.pinned DESC, c.updated_at DESC
                    LIMIT ?
                    """,
                    (user_id, limit),
                ).fetchall()
        return [self._row_to_conversation_summary(row) for row in rows]

    def create_conversation(
        self,
        *,
        conversation_id: str | None = None,
        title: str = "Trò chuyện mới",
        title_source: str = "initial",
        draft: str = "",
        user_id: str | None = None,
    ) -> dict:
        conv_id = (conversation_id or "").strip() or uuid4().hex
        clean_title = (title or "Trò chuyện mới").strip()[:120] or "Trò chuyện mới"
        source = title_source if title_source in {"initial", "llm", "user"} else "initial"
        now = _now_iso()
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO conversations (id, user_id, title, title_source, draft, pinned, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, 0, ?, ?)
                """,
                (conv_id, user_id, clean_title, source, draft or "", now, now),
            )
            self._conn.commit()
        return self.get_conversation(conv_id, user_id=user_id)  # type: ignore[return-value]

    def ensure_conversation(
        self,
        conversation_id: str,
        *,
        title: str = "Trò chuyện mới",
        user_id: str | None = None,
    ) -> dict:
        with self._lock:
            owner_row = self._conn.execute(
                "SELECT user_id FROM conversations WHERE id = ?",
                (conversation_id,),
            ).fetchone()
            if owner_row is not None:
                if owner_row["user_id"] != user_id:
                    raise PermissionError("Không có quyền truy cập cuộc trò chuyện này.")
                return self.get_conversation(conversation_id, user_id=user_id)  # type: ignore[return-value]
        return self.create_conversation(
            conversation_id=conversation_id, title=title, user_id=user_id
        )

    def get_conversation(
        self, conversation_id: str, *, user_id: str | None = None, admin: bool = False
    ) -> dict | None:
        owner_filter = "" if admin else " AND user_id IS ?"
        params = (conversation_id,) if admin else (conversation_id, user_id)
        with self._lock:
            row = self._conn.execute(
                f"""
                SELECT id, title, title_source, draft, pinned, context_summary, compacted_seq,
                       created_at, updated_at
                FROM conversations
                WHERE id = ?{owner_filter}
                """,
                params,
            ).fetchone()
            if row is None:
                return None
            msg_rows = self._conn.execute(
                """
                SELECT id, seq, role, text, payload_json, result_json, thinking_json, created_at
                FROM messages
                WHERE conversation_id = ?
                ORDER BY seq ASC
                """,
                (conversation_id,),
            ).fetchall()
        conv = self._row_to_conversation_summary(row, message_count=len(msg_rows))
        conv["context_summary"] = row["context_summary"] or ""
        conv["compacted_seq"] = int(row["compacted_seq"] or 0)
        conv["messages"] = [self._row_to_message(item) for item in msg_rows]
        return conv

    def update_conversation_context(
        self,
        conversation_id: str,
        *,
        context_summary: str,
        compacted_seq: int,
        user_id: str | None = None,
    ) -> None:
        """Cập nhật bản tóm tắt nén (auto-compact) và mốc seq đã nén của cuộc trò chuyện."""
        with self._lock:
            self._conn.execute(
                """
                UPDATE conversations
                SET context_summary = ?, compacted_seq = ?
                WHERE id = ? AND user_id IS ?
                """,
                (
                    (context_summary or "")[:2000],
                    max(0, int(compacted_seq)),
                    conversation_id,
                    user_id,
                ),
            )
            self._conn.commit()

    def update_conversation(
        self,
        conversation_id: str,
        *,
        title: str | None = None,
        title_source: str | None = None,
        only_if_initial_title: bool = False,
        draft: str | None = None,
        pinned: bool | None = None,
        touch_updated_at: bool = True,
        user_id: str | None = None,
    ) -> dict | None:
        with self._lock:
            current = self._conn.execute(
                "SELECT id, title, title_source, draft, pinned FROM conversations WHERE id = ? AND user_id IS ?",
                (conversation_id, user_id),
            ).fetchone()
            if current is None:
                return None
            updates: list[str] = []
            params: list[object] = []
            if title is not None:
                cleaned = title.strip()[:120]
                if cleaned and (not only_if_initial_title or current["title_source"] == "initial"):
                    updates.append("title = ?")
                    params.append(cleaned)
                    if title_source in {"initial", "llm", "user"}:
                        updates.append("title_source = ?")
                        params.append(title_source)
            if draft is not None:
                updates.append("draft = ?")
                params.append(draft[:2000])
            if pinned is not None:
                updates.append("pinned = ?")
                params.append(1 if pinned else 0)
            if not updates:
                return self.get_conversation(conversation_id, user_id=user_id)
            if touch_updated_at:
                updates.append("updated_at = ?")
                params.append(_now_iso())
            params.extend([conversation_id, user_id])
            self._conn.execute(
                f"UPDATE conversations SET {', '.join(updates)} WHERE id = ? AND user_id IS ?",
                params,
            )
            self._conn.commit()
        return self.get_conversation(conversation_id, user_id=user_id)

    def delete_conversation(
        self, conversation_id: str, *, user_id: str | None = None, admin: bool = False
    ) -> bool:
        with self._lock:
            if admin:
                cursor = self._conn.execute(
                    "DELETE FROM conversations WHERE id = ?", (conversation_id,)
                )
            else:
                cursor = self._conn.execute(
                    "DELETE FROM conversations WHERE id = ? AND user_id IS ?",
                    (conversation_id, user_id),
                )
            self._conn.commit()
            return cursor.rowcount > 0

    def append_message(
        self,
        conversation_id: str,
        *,
        role: str,
        text: str | None = None,
        payload: dict | None = None,
        result: dict | None = None,
        thinking: dict | None = None,
        user_id: str | None = None,
    ) -> dict:
        if role not in {"user", "assistant"}:
            raise ValueError("role phải là 'user' hoặc 'assistant'")
        msg_id = uuid4().hex
        now = _now_iso()
        with self._lock:
            exists = self._conn.execute(
                "SELECT user_id FROM conversations WHERE id = ?", (conversation_id,)
            ).fetchone()
            if exists is None:
                self._conn.execute(
                    """
                    INSERT INTO conversations (id, user_id, title, title_source, draft, pinned, created_at, updated_at)
                    VALUES (?, ?, ?, 'initial', '', 0, ?, ?)
                    """,
                    (
                        conversation_id,
                        user_id,
                        ((text or "Trò chuyện mới").strip()[:70] or "Trò chuyện mới"),
                        now,
                        now,
                    ),
                )
            elif exists["user_id"] != user_id:
                raise PermissionError("Không có quyền ghi vào cuộc trò chuyện của người dùng khác.")
            next_seq = int(
                self._conn.execute(
                    "SELECT COALESCE(MAX(seq), 0) + 1 FROM messages WHERE conversation_id = ?",
                    (conversation_id,),
                ).fetchone()[0]
            )
            self._conn.execute(
                """
                INSERT INTO messages (
                    id, conversation_id, seq, role, text, payload_json, result_json, thinking_json, created_at
                )
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    msg_id,
                    conversation_id,
                    next_seq,
                    role,
                    text,
                    _json_dumps(payload),
                    _json_dumps(result),
                    _json_dumps(thinking),
                    now,
                ),
            )
            self._conn.execute(
                "UPDATE conversations SET updated_at = ?, draft = CASE WHEN ? = 'user' THEN '' ELSE draft END WHERE id = ?",
                (now, role, conversation_id),
            )
            self._conn.commit()
            row = self._conn.execute(
                """
                SELECT id, seq, role, text, payload_json, result_json, thinking_json, created_at
                FROM messages
                WHERE id = ?
                """,
                (msg_id,),
            ).fetchone()
        return self._row_to_message(row)

    def import_conversations(self, items: list[dict], *, user_id: str | None = None) -> int:
        """Nhập lịch sử cũ từ trình duyệt vào SQLite (bỏ qua ID đã tồn tại)."""
        imported = 0
        with self._lock:
            for item in items:
                if not isinstance(item, dict):
                    continue
                conv_id = str(item.get("id") or "").strip() or uuid4().hex
                exists = self._conn.execute(
                    "SELECT 1 FROM conversations WHERE id = ?", (conv_id,)
                ).fetchone()
                if exists is not None:
                    continue
                title = str(item.get("title") or "Trò chuyện mới").strip()[:120] or "Trò chuyện mới"
                draft = str(item.get("draft") or "")[:2000]
                now = _now_iso()
                self._conn.execute(
                    """
                    INSERT INTO conversations (id, user_id, title, title_source, draft, pinned, created_at, updated_at)
                    VALUES (?, ?, ?, 'user', ?, 0, ?, ?)
                    """,
                    (conv_id, user_id, title, draft, now, now),
                )
                raw_messages = item.get("messages")
                if isinstance(raw_messages, list):
                    for seq, msg in enumerate(raw_messages, start=1):
                        if not isinstance(msg, dict) or msg.get("role") not in {
                            "user",
                            "assistant",
                        }:
                            continue
                        self._conn.execute(
                            """
                            INSERT INTO messages (
                                id, conversation_id, seq, role, text, payload_json, result_json, thinking_json, created_at
                            )
                            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                            """,
                            (
                                uuid4().hex,
                                conv_id,
                                seq,
                                msg["role"],
                                msg.get("text") if isinstance(msg.get("text"), str) else None,
                                _json_dumps(
                                    msg.get("payload")
                                    if isinstance(msg.get("payload"), dict)
                                    else None
                                ),
                                _json_dumps(
                                    msg.get("result")
                                    if isinstance(msg.get("result"), dict)
                                    else None
                                ),
                                _json_dumps(
                                    msg.get("thinking")
                                    if isinstance(msg.get("thinking"), dict)
                                    else None
                                ),
                                now,
                            ),
                        )
                imported += 1
            self._conn.commit()
        return imported

    # --- Bộ nhớ đệm QA bền vững trên SQLite ---

    def get_cache(self, cache_key: str) -> dict | None:
        now = time.time()
        with self._lock:
            row = self._conn.execute(
                """
                SELECT response_json, meta_json, expires_at
                FROM qa_cache
                WHERE cache_key = ?
                """,
                (cache_key,),
            ).fetchone()
            if row is None:
                return None
            if float(row["expires_at"]) <= now:
                self._conn.execute("DELETE FROM qa_cache WHERE cache_key = ?", (cache_key,))
                self._conn.commit()
                return None
            self._conn.execute(
                "UPDATE qa_cache SET hit_count = hit_count + 1 WHERE cache_key = ?",
                (cache_key,),
            )
            self._conn.commit()
        response = _json_loads(row["response_json"])
        meta = _json_loads(row["meta_json"])
        if not isinstance(response, dict):
            return None
        return {
            "response": response,
            **(meta if isinstance(meta, dict) else {}),
        }

    def put_cache(
        self,
        cache_key: str,
        *,
        question_norm: str,
        system: str,
        model_profile: str,
        response: dict,
        meta: dict,
        ttl_seconds: float = 86400.0,
    ) -> None:
        now = time.time()
        expires = now + max(60.0, float(ttl_seconds))
        with self._lock:
            self._conn.execute(
                """
                INSERT INTO qa_cache (
                    cache_key, question_norm, system, model_profile,
                    response_json, meta_json, hit_count, created_at, expires_at
                )
                VALUES (?, ?, ?, ?, ?, ?, 0, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    response_json = excluded.response_json,
                    meta_json = excluded.meta_json,
                    created_at = excluded.created_at,
                    expires_at = excluded.expires_at
                """,
                (
                    cache_key,
                    question_norm,
                    system,
                    model_profile,
                    json.dumps(response, ensure_ascii=False, allow_nan=False),
                    json.dumps(meta, ensure_ascii=False, allow_nan=False),
                    now,
                    expires,
                ),
            )
            self._conn.execute("DELETE FROM qa_cache WHERE expires_at <= ?", (now,))
            count = int(self._conn.execute("SELECT COUNT(*) FROM qa_cache").fetchone()[0])
            if count > self.max_cache_entries:
                overflow = count - self.max_cache_entries
                self._conn.execute(
                    """
                    DELETE FROM qa_cache
                    WHERE cache_key IN (
                        SELECT cache_key FROM qa_cache ORDER BY created_at ASC LIMIT ?
                    )
                    """,
                    (overflow,),
                )
            self._conn.commit()

    @staticmethod
    def _row_to_conversation_summary(row: sqlite3.Row, *, message_count: int | None = None) -> dict:
        return {
            "id": row["id"],
            "title": row["title"],
            "title_source": row["title_source"],
            "draft": row["draft"],
            "pinned": bool(row["pinned"]),
            "created_at": row["created_at"],
            "updated_at": row["updated_at"],
            "message_count": (
                int(row["message_count"])
                if message_count is None and "message_count" in set(row.keys())
                else int(message_count or 0)
            ),
        }

    @staticmethod
    def _row_to_message(row: sqlite3.Row) -> dict:
        message: dict = {
            "id": row["id"],
            "seq": int(row["seq"]),
            "role": row["role"],
            "created_at": row["created_at"],
        }
        if row["text"] is not None:
            message["text"] = row["text"]
        payload = _json_loads(row["payload_json"])
        if isinstance(payload, dict):
            message["payload"] = payload
        result = _json_loads(row["result_json"])
        if isinstance(result, dict):
            message["result"] = result
        thinking = _json_loads(row["thinking_json"])
        if isinstance(thinking, dict):
            message["thinking"] = thinking
        return message
