"""Kiểm thử cơ chế bảo mật Web/API, chống IDOR/CSRF và đăng nhập Google OAuth 2.0 + PKCE."""

from __future__ import annotations

import asyncio
import json
import subprocess
import urllib.parse
from http.cookies import SimpleCookie
from pathlib import Path
from typing import Any

import pytest

from labor_law_rag.api.auth import (
    OAUTH_STATE_COOKIE_NAME,
    SESSION_COOKIE_NAME,
    AuthConfig,
    hash_password,
    sanitize_next_path,
    sign_token,
    verify_signed_token,
)
from labor_law_rag.api.database import LexiDatabase
from labor_law_rag.api.server import create_app


class _StubService:
    def __init__(self) -> None:
        self.model_profiles = [
            {"id": "pro", "label": "Pro", "default": True},
            {"id": "balance", "label": "Balance"},
            {"id": "flash", "label": "Flash"},
        ]
        self.default_model_profile = "pro"

    def health(self) -> dict[str, Any]:
        return {
            "status": "ready",
            "systems": ["c1"],
            "model_profiles": self.model_profiles,
            "default_model_profile": self.default_model_profile,
        }

    def documents(self) -> dict[str, Any]:
        return {"documents": []}

    def ask(self, question: str, **kwargs: Any) -> dict[str, Any]:
        return {
            "question": question,
            "system": "C1",
            "model_profile": kwargs.get("model_profile") or "balance",
            "status": "ANSWERED",
            "answer": "Nội dung trả lời thử nghiệm.",
            "citations": [],
            "evidence": [],
            "evidence_path": [],
        }


class _AsgiSessionClient:
    """ASGI test client thuần stdlib (không phụ thuộc httpx) hỗ trợ cookie jar."""

    def __init__(self, app: Any) -> None:
        self.app = app
        self.cookies: dict[str, str] = {}

    def request(
        self,
        method: str,
        path_with_query: str,
        *,
        json_body: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> tuple[int, dict[str, str], bytes]:
        parsed = urllib.parse.urlsplit(path_with_query)
        raw_body = json.dumps(json_body).encode("utf-8") if json_body is not None else b""
        req_headers: list[tuple[bytes, bytes]] = [(b"host", b"testserver")]
        if json_body is not None:
            req_headers.extend(
                [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(raw_body)).encode("ascii")),
                ]
            )
        if self.cookies:
            cookie_str = "; ".join(f"{k}={v}" for k, v in self.cookies.items())
            req_headers.append((b"cookie", cookie_str.encode("latin-1")))
        for k, v in (headers or {}).items():
            req_headers.append((k.lower().encode("latin-1"), v.encode("latin-1")))

        scope = {
            "type": "http",
            "asgi": {"version": "3.0"},
            "http_version": "1.1",
            "method": method.upper(),
            "scheme": "http",
            "path": parsed.path,
            "query_string": parsed.query.encode("latin-1"),
            "headers": req_headers,
            "client": ("127.0.0.1", 12345),
            "server": ("testserver", 80),
        }
        sent = False
        status = 500
        resp_headers: dict[str, str] = {}
        chunks: list[bytes] = []

        async def receive() -> dict[str, Any]:
            nonlocal sent
            if not sent:
                sent = True
                return {"type": "http.request", "body": raw_body, "more_body": False}
            return {"type": "http.disconnect"}

        async def send(message: dict[str, Any]) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = int(message["status"])
                for raw_k, raw_v in message.get("headers") or []:
                    key = raw_k.decode("latin-1").lower()
                    val = raw_v.decode("latin-1")
                    if key == "set-cookie":
                        jar = SimpleCookie()
                        jar.load(val)
                        for cname, morsel in jar.items():
                            if morsel["max-age"] == "0" or morsel.value == "":
                                self.cookies.pop(cname, None)
                            else:
                                self.cookies[cname] = morsel.value
                    else:
                        resp_headers[key] = val
            elif message["type"] == "http.response.body":
                chunks.append(message.get("body", b""))

        asyncio.run(self.app(scope, receive, send))
        return status, resp_headers, b"".join(chunks)


def _make_auth_app(
    tmp_path: Path,
    *,
    allowed_domains: frozenset[str] = frozenset(),
    profile_by_code: dict[str, dict[str, Any]] | None = None,
) -> tuple[Any, LexiDatabase]:
    frontend = tmp_path / "frontend"
    (frontend / "static").mkdir(parents=True)
    (frontend / "index.html").write_text("<html><body>Lexi</body></html>", encoding="utf-8")
    db = LexiDatabase(tmp_path / "auth.sqlite3")
    cfg = AuthConfig(
        google_client_id="test-client-id",
        google_client_secret="test-client-secret",
        session_secret="super-secret-signing-key-32bytes",
        auth_required=True,
        allowed_domains=allowed_domains,
    )
    profiles = profile_by_code or {
        "code-alice": {
            "sub": "sub-alice-001",
            "email": "alice@example.com",
            "email_verified": True,
            "name": "Alice Nguyen",
            "picture": "https://lh3.googleusercontent.com/a/alice",
        },
        "code-bob": {
            "sub": "sub-bob-002",
            "email": "bob@example.com",
            "email_verified": True,
            "name": "Bob Tran",
            "picture": "https://lh3.googleusercontent.com/a/bob",
        },
    }

    def fake_exchange(**kwargs: Any) -> dict[str, Any]:
        code = kwargs["code"]
        if code not in profiles:
            raise ValueError("Invalid code")
        assert kwargs["code_verifier"]
        return profiles[code]

    app = create_app(
        _StubService(),
        frontend,
        db=db,
        auth_config=cfg,
        oauth_exchange=fake_exchange,
    )
    return app, db


def _login_as(client: _AsgiSessionClient, code: str, *, proto: str = "http") -> dict[str, Any]:
    headers = {"X-Forwarded-Proto": proto} if proto == "https" else {}
    status, resp_headers, _ = client.request(
        "GET", "/api/auth/google/login?next=/%23chat", headers=headers
    )
    assert status == 302
    assert OAUTH_STATE_COOKIE_NAME in client.cookies
    auth_url = urllib.parse.urlsplit(resp_headers["location"])
    qs = urllib.parse.parse_qs(auth_url.query)
    assert qs["code_challenge_method"] == ["S256"]
    assert qs["client_id"] == ["test-client-id"]
    state = qs["state"][0]

    cb_status, cb_headers, _ = client.request(
        "GET", f"/api/auth/google/callback?code={code}&state={state}", headers=headers
    )
    assert cb_status == 302
    assert cb_headers["location"] == "/#chat"
    assert SESSION_COOKIE_NAME in client.cookies

    me_status, _, me_raw = client.request("GET", "/api/auth/me")
    assert me_status == 200
    data = json.loads(me_raw)
    assert data["authenticated"] is True
    return data


def test_optional_auth_keeps_signed_in_history_private(tmp_path: Path) -> None:
    config = AuthConfig(auth_required=False)
    (tmp_path / "static").mkdir()
    db = LexiDatabase(tmp_path / "history.sqlite3")
    try:
        user = db.create_local_user(
            username="history_owner", email="history@example.test", password_hash="unused"
        )
        private = db.create_conversation(title="Lịch sử riêng", user_id=user["id"])
        guest = db.create_conversation(title="Lịch sử khách")
        db.append_message(private["id"], role="user", text="Tin riêng", user_id=user["id"])
        client = _AsgiSessionClient(create_app(_StubService(), tmp_path, db=db, auth_config=config))

        status, _, body = client.request("GET", "/api/conversations")
        assert status == 200
        assert [row["id"] for row in json.loads(body)["conversations"]] == [guest["id"]]
        status, _, body = client.request("GET", "/api/conversations/export")
        assert status == 200
        assert [row["id"] for row in json.loads(body)["conversations"]] == [guest["id"]]

        path = f"/api/conversations/{private['id']}"
        assert client.request("GET", path)[0] == 404
        assert client.request("PATCH", path, json_body={"title": "Đổi tên"})[0] == 404
        assert client.request("DELETE", path)[0] == 404
        assert (
            client.request(
                "POST",
                "/api/ask",
                json_body={"question": "Quy định thử việc?", "conversation_id": private["id"]},
            )[0]
            == 403
        )
        conv_user = db.get_conversation(private["id"], user_id=user["id"])
        assert conv_user is not None and conv_user["title"] == "Lịch sử riêng"
        conv_admin = db.get_conversation(private["id"], admin=True)
        assert conv_admin is not None and conv_admin["messages"][0]["text"] == "Tin riêng"
        assert db.delete_conversation(private["id"], admin=True)
        assert client.request("GET", f"/api/conversations/{guest['id']}")[0] == 200
    finally:
        db.close()


def test_reserved_admin_requires_verified_google_link(tmp_path: Path) -> None:
    email = "reserved-admin@example.test"
    password = "fixture-pass123"
    config = AuthConfig(admin_emails=frozenset({email}))
    (tmp_path / "static").mkdir()
    db = LexiDatabase(tmp_path / "admin-link.sqlite3")
    try:
        client = _AsgiSessionClient(create_app(_StubService(), tmp_path, db=db, auth_config=config))
        status, _, _ = client.request(
            "POST",
            "/api/auth/register",
            json_body={"username": "reserved_user", "email": email, "password": password},
        )
        assert status == 403
        assert db.get_user_by_identifier(email) is None

        old_user = db.create_local_user(
            username="reserved_user",
            email=email,
            password_hash=hash_password(password),
            email_verified=True,
        )
        db.update_user_role(old_user["id"], "admin", protected_emails=config.admin_emails)
        old_session = db.create_session(old_user["id"], ttl_seconds=600)
        client.cookies[SESSION_COOKIE_NAME] = sign_token(
            old_session["session_id"], config.effective_secret
        )
        status, _, body = client.request("GET", "/api/auth/me")
        assert status == 200
        assert not json.loads(body)["authenticated"]
        assert (
            client.request(
                "POST", "/api/auth/login", json_body={"identifier": email, "password": password}
            )[0]
            == 403
        )

        with pytest.raises(ValueError):
            db.upsert_google_user(
                google_sub="google-reserved",
                email=email,
                email_verified=False,
                name="Quản trị",
                admin_emails=config.admin_emails,
            )
        google_user = db.upsert_google_user(
            google_sub="google-reserved",
            email=email,
            email_verified=True,
            name="Quản trị",
            admin_emails=config.admin_emails,
        )
        assert google_user["id"] == old_user["id"]
        assert google_user["role"] == "admin"
        assert google_user["auth_provider"] == "google"
        refreshed_user = db.get_user_by_identifier(email)
        assert refreshed_user is not None and not refreshed_user["password_hash"]
        assert db.get_session(old_session["session_id"]) is None
        new_session = db.create_session(google_user["id"], ttl_seconds=600)
        loaded_session = db.get_session(new_session["session_id"])
        assert loaded_session is not None and loaded_session["user"]["role"] == "admin"
    finally:
        db.close()


def test_token_signing_and_open_redirect_protection() -> None:
    signed = sign_token("ses_abc", "secret-1")
    assert verify_signed_token(signed, "secret-1") == "ses_abc"
    assert verify_signed_token(signed, "wrong-secret") is None
    assert verify_signed_token(signed + "tamper", "secret-1") is None

    assert sanitize_next_path("/#chat") == "/#chat"
    assert sanitize_next_path("/documents/doc-1") == "/documents/doc-1"
    assert sanitize_next_path("https://evil.example/phish") == "/#chat"
    assert sanitize_next_path("//evil.example/phish") == "/#chat"
    assert sanitize_next_path("/\\evil.example") == "/#chat"


def test_security_headers_and_auth_required_gate(tmp_path: Path) -> None:
    app, db = _make_auth_app(tmp_path)
    client = _AsgiSessionClient(app)
    try:
        status, headers, _ = client.request("GET", "/")
        assert status == 200
        assert headers["x-content-type-options"] == "nosniff"
        assert headers["x-frame-options"] == "DENY"
        assert headers["referrer-policy"] == "strict-origin-when-cross-origin"

        # Chưa đăng nhập bị chặn 401 ở các endpoint cá nhân / tốn GPU
        assert client.request("GET", "/api/conversations")[0] == 401
        assert client.request("POST", "/api/conversations", json_body={"title": "Test"})[0] == 401
        assert client.request("POST", "/api/ask", json_body={"question": "Thử việc?"})[0] == 401
    finally:
        db.close()


def test_google_oauth_pkce_csrf_idor_and_logout(tmp_path: Path) -> None:
    app, db = _make_auth_app(tmp_path)
    client_alice = _AsgiSessionClient(app)
    try:
        alice_me = _login_as(client_alice, "code-alice", proto="https")
        assert alice_me["user"]["email"] == "alice@example.com"
        alice_csrf = alice_me["csrf_token"]

        # Thiếu CSRF token bị chặn 403
        no_csrf_status, _, _ = client_alice.request(
            "POST", "/api/conversations", json_body={"title": "Của Alice"}
        )
        assert no_csrf_status == 403

        # Tạo hội thoại và hỏi với CSRF token hợp lệ
        create_status, _, create_raw = client_alice.request(
            "POST",
            "/api/conversations",
            json_body={"title": "Hợp đồng thử việc"},
            headers={"X-CSRF-Token": alice_csrf},
        )
        assert create_status == 200
        conv_id = json.loads(create_raw)["conversation"]["id"]

        ask_status, _, _ = client_alice.request(
            "POST",
            "/api/ask",
            json_body={"question": "Thử việc tối đa bao lâu?", "conversation_id": conv_id},
            headers={"X-CSRF-Token": alice_csrf},
        )
        assert ask_status == 200

        # Bob đăng nhập trên client khác: không thấy và không sửa/xóa được hội thoại của Alice (chống IDOR)
        client_bob = _AsgiSessionClient(app)
        bob_me = _login_as(client_bob, "code-bob")
        bob_csrf = bob_me["csrf_token"]
        _, _, bob_list_raw = client_bob.request("GET", "/api/conversations")
        assert json.loads(bob_list_raw)["conversations"] == []
        assert client_bob.request("GET", f"/api/conversations/{conv_id}")[0] == 404
        assert (
            client_bob.request(
                "PATCH",
                f"/api/conversations/{conv_id}",
                json_body={"title": "Chiếm quyền"},
                headers={"X-CSRF-Token": bob_csrf},
            )[0]
            == 404
        )
        assert (
            client_bob.request(
                "DELETE",
                f"/api/conversations/{conv_id}",
                headers={"X-CSRF-Token": bob_csrf},
            )[0]
            == 404
        )
        assert (
            client_bob.request(
                "POST",
                "/api/ask",
                json_body={"question": "Ghi đè", "conversation_id": conv_id},
                headers={"X-CSRF-Token": bob_csrf},
            )[0]
            == 403
        )

        # Logout thu hồi session trong DB
        saved_cookie = client_alice.cookies.get(SESSION_COOKIE_NAME)
        logout_status, _, _ = client_alice.request(
            "POST", "/api/auth/logout", headers={"X-CSRF-Token": alice_csrf}
        )
        assert logout_status == 200
        _, _, me_after_raw = client_alice.request("GET", "/api/auth/me")
        assert json.loads(me_after_raw)["authenticated"] is False

        # Dùng lại cookie cũ sau khi logout vẫn bị từ chối 401
        reused = _AsgiSessionClient(app)
        reused.cookies[SESSION_COOKIE_NAME] = saved_cookie or ""
        assert reused.request("GET", "/api/conversations")[0] == 401
    finally:
        db.close()


def test_allowed_google_domains_policy(tmp_path: Path) -> None:
    app, db = _make_auth_app(tmp_path, allowed_domains=frozenset({"company.vn"}))
    client = _AsgiSessionClient(app)
    try:
        _, resp_headers, _ = client.request("GET", "/api/auth/google/login")
        state = urllib.parse.parse_qs(urllib.parse.urlsplit(resp_headers["location"]).query)[
            "state"
        ][0]
        cb_status, cb_headers, _ = client.request(
            "GET", f"/api/auth/google/callback?code=code-alice&state={state}"
        )
        assert cb_status == 302
        assert cb_headers["location"] == "/?auth_error=forbidden#chat"
        _, _, me_raw = client.request("GET", "/api/auth/me")
        assert json.loads(me_raw)["authenticated"] is False
    finally:
        db.close()


def test_pro_model_locked_and_user_session_management(tmp_path: Path) -> None:
    app, db = _make_auth_app(tmp_path)
    alice_1 = _AsgiSessionClient(app)
    alice_2 = _AsgiSessionClient(app)
    bob = _AsgiSessionClient(app)
    try:
        # Kiểm tra /api/health đánh dấu model Pro bị khóa và chuyển default sang balance
        _, _, health_raw = alice_1.request("GET", "/api/health")
        health_data = json.loads(health_raw)
        assert health_data["default_model_profile"] == "balance"
        pro_entry = next(p for p in health_data["model_profiles"] if p["id"] == "pro")
        assert pro_entry["disabled"] is True

        alice_me = _login_as(alice_1, "code-alice")
        alice_csrf = alice_me["csrf_token"]
        _login_as(alice_2, "code-alice")
        bob_me = _login_as(bob, "code-bob")
        bob_csrf = bob_me["csrf_token"]

        # Chặn gọi model Pro (403)
        pro_status, _, _ = alice_1.request(
            "POST",
            "/api/ask",
            json_body={"question": "Hỏi thử Pro", "model_profile": "pro"},
            headers={"X-CSRF-Token": alice_csrf},
        )
        assert pro_status == 403

        # Tạo chat cho Alice và Bob
        c_alice = alice_1.request(
            "POST",
            "/api/conversations",
            json_body={"title": "Chat Alice"},
            headers={"X-CSRF-Token": alice_csrf},
        )
        assert c_alice[0] == 200
        c_bob = bob.request(
            "POST",
            "/api/conversations",
            json_body={"title": "Chat Bob"},
            headers={"X-CSRF-Token": bob_csrf},
        )
        assert c_bob[0] == 200

        # Kiểm tra /api/auth/sessions trả 2 phiên của Alice + thống kê
        s_status, _, s_raw = alice_1.request("GET", "/api/auth/sessions")
        assert s_status == 200
        s_data = json.loads(s_raw)
        assert s_data["stats"]["conversations"] == 1
        assert len(s_data["sessions"]) == 2
        assert sum(1 for s in s_data["sessions"] if s["is_current"]) == 1

        # Xuất lịch sử của Alice chỉ chứa chat của Alice
        exp_status, _, exp_raw = alice_1.request("GET", "/api/conversations/export")
        assert exp_status == 200
        exp_data = json.loads(exp_raw)
        assert [c["title"] for c in exp_data["conversations"]] == ["Chat Alice"]

        # Thu hồi các phiên khác của Alice -> alice_2 mất phiên, alice_1 vẫn dùng được
        rev_status, _, rev_raw = alice_1.request(
            "POST", "/api/auth/sessions/revoke-others", headers={"X-CSRF-Token": alice_csrf}
        )
        assert rev_status == 200
        assert json.loads(rev_raw)["revoked"] == 1
        assert alice_2.request("GET", "/api/conversations")[0] == 401

        # Xóa toàn bộ chat của Alice -> chỉ xóa của Alice, Bob vẫn còn nguyên
        del_status, _, del_raw = alice_1.request(
            "DELETE", "/api/conversations", headers={"X-CSRF-Token": alice_csrf}
        )
        assert del_status == 200
        assert json.loads(del_raw)["deleted"] == 1
        assert json.loads(alice_1.request("GET", "/api/conversations")[2])["conversations"] == []
        bob_list = json.loads(bob.request("GET", "/api/conversations")[2])["conversations"]
        assert [c["title"] for c in bob_list] == ["Chat Bob"]
    finally:
        db.close()


def test_localhost_base_url_and_launcher_kaggle_push(tmp_path: Path, monkeypatch: Any) -> None:
    from labor_law_rag.api.auth import resolve_base_url, resolve_google_redirect_uri
    from labor_law_rag.api.launcher import push_kaggle_kernel_if_needed, resolve_kernel_dir

    # Kiểm tra base_url mặc định dùng localhost:8000
    assert resolve_base_url({}) == "http://localhost:8000"
    assert resolve_google_redirect_uri({}) == "http://localhost:8000/api/auth/google/callback"

    # Tạo kernel fixture + token giả lập
    kdir = tmp_path / "kernel"
    kdir.mkdir()
    (kdir / "kernel-metadata.json").write_text(
        json.dumps({"id": "phctontrn/tlcn-web-qa-b0-c1"}), encoding="utf-8"
    )
    tok = tmp_path / "access_token2"
    tok.write_text("dummy-kaggle-token\n", encoding="utf-8")
    monkeypatch.setattr(
        "shutil.which", lambda name: "/usr/bin/kaggle" if name == "kaggle" else None
    )

    assert resolve_kernel_dir(kdir) == kdir.resolve()

    calls: list[list[str]] = []

    def fake_runner_running(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        assert kwargs["env"]["KAGGLE_API_TOKEN"] == "dummy-kaggle-token"
        return subprocess.CompletedProcess(
            args=cmd, returncode=0, stdout="KernelWorkerStatus.RUNNING", stderr=""
        )

    res_skip = push_kaggle_kernel_if_needed(kdir, token_file=tok, runner=fake_runner_running)
    assert res_skip["action"] == "skipped_active"
    assert len(calls) == 1

    calls.clear()

    def fake_runner_push(cmd: list[str], **kwargs: Any) -> subprocess.CompletedProcess[str]:
        calls.append(cmd)
        if "status" in cmd:
            return subprocess.CompletedProcess(
                args=cmd, returncode=0, stdout="KernelWorkerStatus.COMPLETE", stderr=""
            )
        return subprocess.CompletedProcess(
            args=cmd, returncode=0, stdout="Kernel version 12 successfully pushed.", stderr=""
        )

    res_push = push_kaggle_kernel_if_needed(kdir, token_file=tok, runner=fake_runner_push)
    assert res_push["action"] == "pushed"
    assert len(calls) == 2
    assert calls[1][1:3] == ["kernels", "push"]


def test_default_admin_email_and_admin_database_ops(tmp_path: Path) -> None:

    from labor_law_rag.api.auth import DEFAULT_ADMIN_EMAILS

    assert "phuctoan235@gmail.com" in DEFAULT_ADMIN_EMAILS
    cfg = AuthConfig.from_env({})
    assert cfg.is_admin_email("phuctoan235@gmail.com") is True
    assert cfg.is_admin_email("PHUCTOAN235@GMAIL.COM") is True
    assert cfg.is_admin_email("other@example.com") is False

    db = LexiDatabase(tmp_path / "admin.sqlite3")
    try:
        admin_user = db.upsert_google_user(
            google_sub="sub-admin-toan",
            email="phuctoan235@gmail.com",
            email_verified=True,
            name="Toàn Trần",
        )
        normal_user = db.upsert_google_user(
            google_sub="sub-normal-1",
            email="user1@example.com",
            email_verified=True,
            name="User One",
        )
        assert admin_user["role"] == "admin"
        assert normal_user["role"] == "user"

        # Không được hạ quyền email admin mặc định phuctoan235@gmail.com
        with pytest.raises(PermissionError):
            db.update_user_role(admin_user["id"], "user")

        # Nâng/hạ quyền cho user thường hoạt động chuẩn
        promoted = db.update_user_role(normal_user["id"], "admin")
        assert promoted is not None and promoted["role"] == "admin"
        demoted = db.update_user_role(normal_user["id"], "user")
        assert demoted is not None and demoted["role"] == "user"

        overview = db.admin_overview()
        assert overview["counts"]["users"] == 2
        assert overview["counts"]["admins"] == 1
        assert len(db.list_users()) == 2
    finally:
        db.close()


def test_email_password_resend_full_flow_and_google_link(tmp_path: Path) -> None:
    import re

    from labor_law_rag.api.auth import hash_password, verify_password

    pw_hash = hash_password("MatKhau2026")
    assert verify_password("MatKhau2026", pw_hash) is True
    assert verify_password("SaiMatKhau1", pw_hash) is False

    frontend = tmp_path / "frontend"
    (frontend / "static").mkdir(parents=True)
    (frontend / "index.html").write_text("<html><body>Lexi</body></html>", encoding="utf-8")
    (frontend / "login.html").write_text("<html><body>Login</body></html>", encoding="utf-8")
    db = LexiDatabase(tmp_path / "resend.sqlite3")
    sent_emails: list[dict[str, Any]] = []

    def fake_resend_sender(url: str, payload: dict[str, Any], api_key: str) -> dict[str, Any]:
        assert url == "https://api.resend.com/emails"
        assert api_key == "re_test_key_123"
        sent_emails.append(payload)
        return {"id": f"email_{len(sent_emails)}"}

    cfg = AuthConfig(
        google_client_id="test-client-id",
        google_client_secret="test-client-secret",
        session_secret="super-secret-signing-key-32bytes",
        auth_required=True,
        resend_api_key="re_test_key_123",
        resend_from_email="Lexi <noreply@sin-studio.tech>",
        email_verification_required=True,
    )

    def fake_exchange(**kwargs: Any) -> dict[str, Any]:
        return {
            "sub": "sub-linked-001",
            "email": "minh.nguyen@example.com",
            "email_verified": True,
            "name": "Minh Nguyen",
            "picture": "https://lh3.googleusercontent.com/a/minh",
        }

    app = create_app(
        _StubService(),
        frontend,
        db=db,
        auth_config=cfg,
        oauth_exchange=fake_exchange,
        email_sender=fake_resend_sender,
    )
    client = _AsgiSessionClient(app)
    try:
        # 1. Đăng ký tài khoản mới -> gửi email xác thực qua Resend (chưa tạo phiên)
        reg_status, _, reg_raw = client.request(
            "POST",
            "/api/auth/register",
            json_body={
                "username": "minhnguyen",
                "email": "minh.nguyen@example.com",
                "password": "Password123",
            },
        )
        assert reg_status == 200
        reg_data = json.loads(reg_raw)
        assert reg_data["registered"] is True
        assert reg_data["requires_verification"] is True
        assert reg_data["authenticated"] is False
        assert len(sent_emails) == 1
        assert sent_emails[0]["to"] == ["minh.nguyen@example.com"]
        assert sent_emails[0]["from"] == "Lexi <noreply@sin-studio.tech>"

        # 2. Chưa xác thực email thì login bị chặn 403 EMAIL_NOT_VERIFIED
        unv_status, _, unv_raw = client.request(
            "POST",
            "/api/auth/login",
            json_body={"identifier": "minhnguyen", "password": "Password123"},
        )
        assert unv_status == 403
        assert json.loads(unv_raw)["code"] == "EMAIL_NOT_VERIFIED"

        # 3. Trích mã OTP 6 chữ số từ email Resend và xác thực -> tự đăng nhập
        otp_match = re.search(r"\[(\d{6})\]", sent_emails[0]["subject"])
        assert otp_match is not None
        otp_code = otp_match.group(1)

        # Thử mã sai trước -> 400
        bad_v_status, _, _ = client.request(
            "POST",
            "/api/auth/verify-email",
            json_body={"email": "minh.nguyen@example.com", "code": "000000"},
        )
        assert bad_v_status == 400

        # Mã đúng -> 200 + set session cookie
        v_status, _, v_raw = client.request(
            "POST",
            "/api/auth/verify-email",
            json_body={"email": "minh.nguyen@example.com", "code": otp_code},
        )
        assert v_status == 200
        v_data = json.loads(v_raw)
        assert v_data["verified"] is True
        assert v_data["authenticated"] is True
        assert SESSION_COOKIE_NAME in client.cookies
        old_cookie = client.cookies[SESSION_COOKIE_NAME]

        # 4. Đăng nhập bằng username sau khi đã xác thực
        client2 = _AsgiSessionClient(app)
        login_status, _, login_raw = client2.request(
            "POST",
            "/api/auth/login",
            json_body={"identifier": "minhnguyen", "password": "Password123"},
        )
        assert login_status == 200
        assert json.loads(login_raw)["user"]["username"] == "minhnguyen"

        # 5. Quên mật khẩu -> gửi email đặt lại qua Resend -> đặt mật khẩu mới -> thu hồi phiên cũ
        fp_status, _, _ = client2.request(
            "POST",
            "/api/auth/forgot-password",
            json_body={"identifier": "minh.nguyen@example.com"},
        )
        assert fp_status == 200
        assert len(sent_emails) == 2
        reset_token_match = re.search(r"reset_token=([A-Za-z0-9_-]+)", sent_emails[1]["text"])
        assert reset_token_match is not None
        reset_token = reset_token_match.group(1)

        rp_status, _, rp_raw = client2.request(
            "POST",
            "/api/auth/reset-password",
            json_body={"token": reset_token, "new_password": "NewPassword999"},
        )
        assert rp_status == 200
        assert json.loads(rp_raw)["reset"] is True

        # Phiên cũ phải bị thu hồi ngay sau khi đổi mật khẩu
        old_client = _AsgiSessionClient(app)
        old_client.cookies[SESSION_COOKIE_NAME] = old_cookie
        assert old_client.request("GET", "/api/conversations")[0] == 401

        # Mật khẩu cũ thất bại, mật khẩu mới đăng nhập thành công
        assert (
            client2.request(
                "POST",
                "/api/auth/login",
                json_body={"identifier": "minh.nguyen@example.com", "password": "Password123"},
            )[0]
            == 401
        )
        assert (
            client2.request(
                "POST",
                "/api/auth/login",
                json_body={"identifier": "minh.nguyen@example.com", "password": "NewPassword999"},
            )[0]
            == 200
        )

        # 6. Đăng nhập Google cùng email phải tự liên kết với cùng user (không tạo 2 bản ghi trùng)
        client_g = _AsgiSessionClient(app)
        _login_as(client_g, "code-linked")
        users = db.list_users()
        assert len(users) == 1
        assert users[0]["email"] == "minh.nguyen@example.com"
        assert users[0]["auth_provider"] == "hybrid"
    finally:
        db.close()
