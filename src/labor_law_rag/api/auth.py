"""Cơ chế bảo mật Web/API và xác thực Google OAuth 2.0 + PKCE cho Lexi.

Thiết kế thuần thư viện chuẩn Python (không phụ thuộc ngoài) để chạy đồng nhất trên cả
FastAPI (`server.py`) và `ThreadingHTTPServer` (`run_local_demo.py`):
- Ký và xác thực session cookie bằng HMAC-SHA256 (`HttpOnly`, `SameSite=Lax`, `Secure` khi HTTPS).
- Luồng Google OAuth 2.0 Authorization Code + PKCE (S256) + `state` + `nonce` chống CSRF/replay.
- Chống Open Redirect với `sanitize_next_path`.
- Kiểm tra `Origin` / `Referer` và `X-CSRF-Token` cho các request thay đổi trạng thái.
- Bộ Security Headers chuẩn (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`, ...).
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import html as _html
import json
import os
import re
import secrets
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from http.cookies import SimpleCookie
from typing import Any

GOOGLE_AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
RESEND_API_URL = "https://api.resend.com/emails"
DEFAULT_RESEND_FROM_EMAIL = "Lexi Pháp luật Lao động <onboarding@resend.dev>"

SESSION_COOKIE_NAME = "lexi_session"
OAUTH_STATE_COOKIE_NAME = "lexi_oauth_state"

DEFAULT_SESSION_TTL_SECONDS = 7 * 24 * 3600
SHORT_SESSION_TTL_SECONDS = 12 * 3600
DEFAULT_OAUTH_STATE_TTL_SECONDS = 600
DEFAULT_EMAIL_TOKEN_TTL_SECONDS = 900
DEFAULT_ADMIN_EMAILS: frozenset[str] = frozenset({"phuctoan235@gmail.com"})

_USERNAME_RE = re.compile(r"^[a-z0-9][a-z0-9_.-]{2,31}$")
_EMAIL_RE = re.compile(r"^[a-zA-Z0-9._%+-]+@[a-zA-Z0-9.-]+\.[a-zA-Z]{2,}$")

# Bộ Security Headers mặc định cho HTML/API (không ghi đè CSP riêng nếu route đã đặt).
DEFAULT_SECURITY_HEADERS: dict[str, str] = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "strict-origin-when-cross-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Cross-Origin-Opener-Policy": "same-origin-allow-popups",
}

_PROCESS_FALLBACK_SECRET = secrets.token_urlsafe(32)


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _parse_csv_set(raw: str | None, *, lowercase: bool = True) -> frozenset[str]:
    if not raw:
        return frozenset()
    items: list[str] = []
    for part in raw.split(","):
        cleaned = part.strip()
        if not cleaned:
            continue
        items.append(cleaned.casefold() if lowercase else cleaned)
    return frozenset(items)


@dataclass(frozen=True)
class AuthConfig:
    """Cấu hình xác thực Google OAuth 2.0, Email/Mật khẩu + Resend và bảo mật phiên."""

    google_client_id: str = ""
    google_client_secret: str = ""
    google_redirect_uri: str = ""
    session_secret: str = ""
    auth_required: bool = False
    session_ttl_seconds: int = DEFAULT_SESSION_TTL_SECONDS
    allowed_emails: frozenset[str] = frozenset()
    allowed_domains: frozenset[str] = frozenset()
    admin_emails: frozenset[str] = DEFAULT_ADMIN_EMAILS
    public_base_url: str = ""
    resend_api_key: str = ""
    resend_from_email: str = ""
    email_verification_required: bool = False

    def is_admin_email(self, email: str | None) -> bool:
        """Kiểm tra email có nằm trong danh sách quản trị viên mặc định/cấu hình không."""
        cleaned = (email or "").strip().casefold()
        return cleaned in (DEFAULT_ADMIN_EMAILS | self.admin_emails)

    @property
    def google_enabled(self) -> bool:
        return bool(self.google_client_id and self.google_client_secret)

    @property
    def resend_enabled(self) -> bool:
        return bool(self.resend_api_key)

    @property
    def effective_resend_from(self) -> str:
        return self.resend_from_email or DEFAULT_RESEND_FROM_EMAIL

    @property
    def effective_secret(self) -> str:
        return self.session_secret or _PROCESS_FALLBACK_SECRET

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> AuthConfig:
        source = env if env is not None else os.environ
        client_id = (source.get("GOOGLE_CLIENT_ID") or "").strip()
        client_secret = (source.get("GOOGLE_CLIENT_SECRET") or "").strip()
        redirect_uri = (source.get("GOOGLE_REDIRECT_URI") or "").strip()
        session_secret = (source.get("LEXI_SESSION_SECRET") or "").strip()
        public_base_url = (source.get("PUBLIC_BASE_URL") or "").strip().rstrip("/")
        resend_api_key = (source.get("RESEND_API_KEY") or "").strip()
        resend_from_email = (source.get("RESEND_FROM_EMAIL") or "").strip()
        google_enabled = bool(client_id and client_secret)
        resend_enabled = bool(resend_api_key)

        raw_required = (source.get("LEXI_AUTH_REQUIRED") or "").strip().casefold()
        if raw_required in {"1", "true", "yes", "on"}:
            auth_required = True
        elif raw_required in {"0", "false", "no", "off"}:
            auth_required = False
        else:
            auth_required = google_enabled or resend_enabled

        raw_verify = (source.get("LEXI_REQUIRE_EMAIL_VERIFICATION") or "").strip().casefold()
        if raw_verify in {"1", "true", "yes", "on"}:
            email_verification_required = True
        elif raw_verify in {"0", "false", "no", "off"}:
            email_verification_required = False
        else:
            email_verification_required = resend_enabled

        try:
            ttl = int(source.get("LEXI_SESSION_TTL_SECONDS") or DEFAULT_SESSION_TTL_SECONDS)
        except ValueError:
            ttl = DEFAULT_SESSION_TTL_SECONDS
        ttl = max(300, ttl)

        return cls(
            google_client_id=client_id,
            google_client_secret=client_secret,
            google_redirect_uri=redirect_uri,
            session_secret=session_secret,
            auth_required=auth_required,
            session_ttl_seconds=ttl,
            allowed_emails=_parse_csv_set(source.get("ALLOWED_GOOGLE_EMAILS")),
            allowed_domains=_parse_csv_set(source.get("ALLOWED_GOOGLE_DOMAINS")),
            admin_emails=DEFAULT_ADMIN_EMAILS | _parse_csv_set(source.get("LEXI_ADMIN_EMAILS")),
            public_base_url=public_base_url,
            resend_api_key=resend_api_key,
            resend_from_email=resend_from_email,
            email_verification_required=email_verification_required,
        )


def sign_token(value: str, secret: str) -> str:
    """Ký chuỗi định danh bằng HMAC-SHA256 để gắn vào cookie."""
    mac = hmac.new(secret.encode("utf-8"), value.encode("utf-8"), hashlib.sha256).digest()
    return f"{value}.{_b64url_encode(mac)}"


def verify_signed_token(signed_value: str | None, secret: str) -> str | None:
    """Kiểm tra chữ ký HMAC-SHA256 của cookie và trả về giá trị gốc nếu hợp lệ."""
    if not signed_value or "." not in signed_value:
        return None
    value, provided_sig = signed_value.rsplit(".", 1)
    if not value or not provided_sig:
        return None
    expected = sign_token(value, secret)
    if not hmac.compare_digest(signed_value, expected):
        return None
    return value


def parse_cookies(cookie_header: str | None) -> dict[str, str]:
    """Phân tích header Cookie an toàn, không ném ngoại lệ khi client gửi cookie lỗi."""
    if not cookie_header:
        return {}
    jar = SimpleCookie()
    try:
        jar.load(cookie_header)
    except Exception:  # noqa: BLE001
        return {}
    return {name: morsel.value for name, morsel in jar.items()}


def build_cookie_header(
    name: str,
    value: str,
    *,
    max_age: int,
    secure: bool,
    http_only: bool = True,
    same_site: str = "Lax",
    path: str = "/",
) -> str:
    """Tạo chuỗi header Set-Cookie với đầy đủ cờ bảo mật."""
    parts = [
        f"{name}={value}",
        f"Path={path}",
        f"Max-Age={max(0, int(max_age))}",
        f"SameSite={same_site}",
    ]
    if http_only:
        parts.append("HttpOnly")
    if secure:
        parts.append("Secure")
    return "; ".join(parts)


def is_https_request(headers: Mapping[str, str], scheme: str = "http") -> bool:
    """Nhận diện HTTPS trực tiếp hoặc qua reverse proxy (Cloudflare Tunnel)."""
    lowered = {str(k).casefold(): str(v) for k, v in headers.items()}
    forwarded_proto = lowered.get("x-forwarded-proto", "").split(",")[0].strip().casefold()
    if forwarded_proto == "https":
        return True
    cf_visitor = lowered.get("cf-visitor", "")
    if '"https"' in cf_visitor.casefold():
        return True
    return scheme.casefold() == "https"


def resolve_base_url(
    headers: Mapping[str, str], scheme: str = "http", config: AuthConfig | None = None
) -> str:
    """Xác định origin công khai (hỗ trợ Cloudflare Tunnel / reverse proxy)."""
    if config is not None and config.public_base_url:
        return config.public_base_url
    lowered = {str(k).casefold(): str(v) for k, v in headers.items()}
    proto = "https" if is_https_request(lowered, scheme=scheme) else (scheme or "http")
    host = (
        lowered.get("x-forwarded-host", "").split(",")[0].strip()
        or lowered.get("host", "").strip()
        or "localhost:8000"
    )
    return f"{proto}://{host}".rstrip("/")


def resolve_google_redirect_uri(
    headers: Mapping[str, str],
    scheme: str = "http",
    config: AuthConfig | None = None,
) -> str:
    """Tạo redirect_uri cho Google OAuth callback."""
    if config is not None and config.google_redirect_uri:
        return config.google_redirect_uri
    base_url = resolve_base_url(headers, scheme=scheme, config=config)
    return f"{base_url}/api/auth/google/callback"


def sanitize_next_path(raw_next: str | None, *, default: str = "/#chat") -> str:
    """Chỉ cho phép chuyển hướng nội bộ sau đăng nhập, chống lỗ hổng Open Redirect."""
    if not raw_next:
        return default
    candidate = raw_next.strip()
    if not candidate.startswith("/") or candidate.startswith("//") or "\\" in candidate:
        return default
    parsed = urllib.parse.urlsplit(candidate)
    if parsed.scheme or parsed.netloc:
        return default
    return candidate


def generate_pkce_pair() -> tuple[str, str]:
    """Sinh cặp `(code_verifier, code_challenge)` chuẩn PKCE S256 (RFC 7636)."""
    verifier = secrets.token_urlsafe(48)
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = _b64url_encode(digest)
    return verifier, challenge


def build_google_authorize_url(
    *,
    client_id: str,
    redirect_uri: str,
    state: str,
    nonce: str,
    code_challenge: str,
) -> str:
    """Dựng URL ủy quyền Google OAuth 2.0 / OIDC."""
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid email profile",
        "state": state,
        "nonce": nonce,
        "code_challenge": code_challenge,
        "code_challenge_method": "S256",
        "access_type": "online",
        "prompt": "select_account",
    }
    return f"{GOOGLE_AUTH_URL}?{urllib.parse.urlencode(params)}"


def _default_http_post(
    url: str, form_data: dict[str, str], timeout: float = 10.0
) -> dict[str, Any]:
    encoded = urllib.parse.urlencode(form_data).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=encoded,
        headers={
            "Content-Type": "application/x-www-form-urlencoded",
            "Accept": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _default_http_get(url: str, headers: dict[str, str], timeout: float = 10.0) -> dict[str, Any]:
    req = urllib.request.Request(url, headers=headers, method="GET")
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def exchange_google_code(
    *,
    code: str,
    client_id: str,
    client_secret: str,
    redirect_uri: str,
    code_verifier: str,
    http_post: Callable[[str, dict[str, str]], dict[str, Any]] | None = None,
    http_get: Callable[[str, dict[str, str]], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Đổi authorization code lấy token và thông tin tài khoản Google đã xác minh."""
    post_fn = http_post or _default_http_post
    get_fn = http_get or _default_http_get
    token_payload = post_fn(
        GOOGLE_TOKEN_URL,
        {
            "code": code,
            "client_id": client_id,
            "client_secret": client_secret,
            "redirect_uri": redirect_uri,
            "code_verifier": code_verifier,
            "grant_type": "authorization_code",
        },
    )
    access_token = str(token_payload.get("access_token") or "").strip()
    if not access_token:
        raise ValueError("Google không trả về access_token hợp lệ.")
    userinfo = get_fn(
        GOOGLE_USERINFO_URL,
        {"Authorization": f"Bearer {access_token}", "Accept": "application/json"},
    )
    if not isinstance(userinfo, dict):
        raise TypeError("Dữ liệu hồ sơ Google không hợp lệ.")
    return userinfo


def validate_google_profile(
    profile: Mapping[str, Any],
    *,
    config: AuthConfig,
) -> dict[str, Any]:
    """Xác thực trường bắt buộc và chính sách whitelist email/domain của Google user."""
    sub = str(profile.get("sub") or "").strip()
    email = str(profile.get("email") or "").strip().casefold()
    email_verified = bool(profile.get("email_verified"))
    if not sub or not email:
        raise ValueError("Tài khoản Google thiếu định danh hoặc email.")
    if not email_verified:
        raise ValueError("Email Google chưa được xác minh.")

    if config.allowed_emails or config.allowed_domains:
        domain = email.split("@", 1)[-1] if "@" in email else ""
        allowed = (email in config.allowed_emails) or (domain in config.allowed_domains)
        if not allowed:
            raise PermissionError("Tài khoản Google này chưa được cấp quyền truy cập hệ thống.")

    name = str(profile.get("name") or email.split("@", 1)[0]).strip()[:120]
    avatar_url = str(profile.get("picture") or "").strip()[:512]
    if avatar_url and not avatar_url.startswith("https://"):
        avatar_url = ""
    return {
        "google_sub": sub,
        "email": email,
        "email_verified": email_verified,
        "name": name or email,
        "avatar_url": avatar_url,
    }


def check_csrf_and_origin(
    headers: Mapping[str, str],
    *,
    expected_csrf_token: str | None,
    scheme: str = "http",
    config: AuthConfig | None = None,
) -> bool:
    """Xác thực CSRF cho request có cookie phiên: kiểm tra Origin/Referer và X-CSRF-Token."""
    lowered = {str(k).casefold(): str(v) for k, v in headers.items()}
    origin = lowered.get("origin", "").strip()
    expected_origin = resolve_base_url(lowered, scheme=scheme, config=config)
    if origin and origin.casefold() != expected_origin.casefold():
        return False
    if not origin:
        referer = lowered.get("referer", "").strip()
        if referer:
            parsed_ref = urllib.parse.urlsplit(referer)
            ref_origin = f"{parsed_ref.scheme}://{parsed_ref.netloc}".casefold()
            if ref_origin != expected_origin.casefold():
                return False

    if not expected_csrf_token:
        return False
    provided_csrf = lowered.get("x-csrf-token", "").strip()
    if not provided_csrf:
        return False
    return hmac.compare_digest(provided_csrf, expected_csrf_token)


# --- Xác thực Email / Username + Mật khẩu & gửi email qua Resend ---


def validate_username(raw_username: str | None) -> str:
    """Chuẩn hóa và kiểm tra tên đăng nhập (3-32 ký tự chữ thường, số, _, ., -)."""
    cleaned = (raw_username or "").strip().casefold()
    if not _USERNAME_RE.fullmatch(cleaned):
        raise ValueError(
            "Tên đăng nhập phải dài 3-32 ký tự, bắt đầu bằng chữ/số và chỉ gồm a-z, 0-9, _, ., -."
        )
    return cleaned


def validate_email_address(raw_email: str | None) -> str:
    """Chuẩn hóa và kiểm tra định dạng email cơ bản."""
    cleaned = (raw_email or "").strip().casefold()
    if len(cleaned) > 254 or not _EMAIL_RE.fullmatch(cleaned):
        raise ValueError("Địa chỉ email không hợp lệ.")
    return cleaned


def validate_password_strength(password: str | None) -> str:
    """Kiểm tra độ dài và độ mạnh tối thiểu của mật khẩu."""
    if not isinstance(password, str) or len(password) < 8:
        raise ValueError("Mật khẩu phải có tối thiểu 8 ký tự.")
    if len(password) > 128:
        raise ValueError("Mật khẩu không được vượt quá 128 ký tự.")
    has_letter = any(ch.isalpha() for ch in password)
    has_digit = any(ch.isdigit() for ch in password)
    if not (has_letter and has_digit):
        raise ValueError("Mật khẩu cần có ít nhất 1 chữ cái và 1 chữ số.")
    return password


def check_email_access_policy(email: str, *, config: AuthConfig) -> None:
    """Kiểm tra chính sách whitelist email/domain nếu hệ thống có giới hạn."""
    if not (config.allowed_emails or config.allowed_domains):
        return
    clean = email.strip().casefold()
    domain = clean.split("@", 1)[-1] if "@" in clean else ""
    if clean not in config.allowed_emails and domain not in config.allowed_domains:
        raise PermissionError("Địa chỉ email này chưa được cấp quyền truy cập hệ thống.")


def hash_password(password: str) -> str:
    """Băm mật khẩu bằng scrypt (chuẩn OWASP, thuần thư viện chuẩn Python)."""
    salt = secrets.token_bytes(16)
    n, r, p = 16384, 8, 1
    derived = hashlib.scrypt(password.encode("utf-8"), salt=salt, n=n, r=r, p=p, dklen=32)
    return f"scrypt${n}${r}${p}${_b64url_encode(salt)}${_b64url_encode(derived)}"


def _b64url_decode(raw: str) -> bytes:
    padding = "=" * (-len(raw) % 4)
    return base64.urlsafe_b64decode((raw + padding).encode("ascii"))


def verify_password(password: str, stored_hash: str | None) -> bool:
    """Kiểm tra mật khẩu theo thời gian hằng (constant-time) với chuỗi hash scrypt."""
    if not password or not stored_hash or not stored_hash.startswith("scrypt$"):
        return False
    parts = stored_hash.split("$")
    if len(parts) != 6:
        return False
    try:
        n = int(parts[1])
        r = int(parts[2])
        p = int(parts[3])
        salt = _b64url_decode(parts[4])
        expected = _b64url_decode(parts[5])
        derived = hashlib.scrypt(
            password.encode("utf-8"),
            salt=salt,
            n=n,
            r=r,
            p=p,
            dklen=len(expected),
        )
    except Exception:  # noqa: BLE001
        return False
    return hmac.compare_digest(derived, expected)


def hash_one_time_secret(value: str) -> str:
    """Băm SHA-256 cho token link hoặc mã OTP 6 số trước khi lưu SQLite."""
    return hashlib.sha256(value.strip().encode("utf-8")).hexdigest()


def generate_one_time_bundle() -> tuple[str, str, str, str]:
    """Sinh `(raw_token, token_hash, raw_otp_code, code_hash)` dùng 1 lần."""
    raw_token = secrets.token_urlsafe(32)
    raw_code = f"{secrets.randbelow(1_000_000):06d}"
    return (
        raw_token,
        hash_one_time_secret(raw_token),
        raw_code,
        hash_one_time_secret(raw_code),
    )


class AuthAttemptLimiter:
    """Giới hạn số lần đăng nhập sai hoặc gửi email xác thực lặp lại (sliding window)."""

    def __init__(self, *, max_attempts: int = 8, window_seconds: float = 900.0) -> None:
        self._max_attempts = max(1, int(max_attempts))
        self._window = float(window_seconds)
        self._lock = threading.Lock()
        self._buckets: dict[str, deque[float]] = {}

    def check_retry_after(self, key: str) -> int | None:
        """Trả về số giây cần chờ nếu `key` đã chạm giới hạn; ngược lại trả `None`."""
        now = time.monotonic()
        with self._lock:
            bucket = self._buckets.get(key)
            if not bucket:
                return None
            cutoff = now - self._window
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            if len(bucket) >= self._max_attempts:
                return max(1, int(self._window - (now - bucket[0])))
            return None

    def record(self, key: str) -> None:
        """Ghi nhận một sự kiện thất bại hoặc gửi email."""
        now = time.monotonic()
        with self._lock:
            bucket = self._buckets.setdefault(key, deque())
            cutoff = now - self._window
            while bucket and bucket[0] <= cutoff:
                bucket.popleft()
            bucket.append(now)

    def clear(self, key: str) -> None:
        """Xóa bộ đếm khi xác thực thành công."""
        with self._lock:
            self._buckets.pop(key, None)


def _default_resend_post(
    url: str, payload: dict[str, Any], api_key: str, timeout: float = 10.0
) -> dict[str, Any]:
    raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=raw,
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
            "Accept": "application/json",
            "User-Agent": "Lexi-Labor-Law-RAG/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as err:
        detail = err.read().decode("utf-8", errors="ignore")[:300]
        raise RuntimeError(f"Resend API trả lỗi HTTP {err.code}: {detail}") from err


def send_resend_email(
    *,
    config: AuthConfig,
    to_email: str,
    subject: str,
    html_body: str,
    text_body: str,
    sender: Callable[[str, dict[str, Any], str], dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Gửi email giao dịch qua Resend REST API (`POST /emails`)."""
    if not config.resend_enabled:
        raise RuntimeError("Resend API chưa được cấu hình (thiếu RESEND_API_KEY).")
    post_fn = sender or _default_resend_post
    payload = {
        "from": config.effective_resend_from,
        "to": [to_email],
        "subject": subject,
        "html": html_body,
        "text": text_body,
    }
    return post_fn(RESEND_API_URL, payload, config.resend_api_key)


def build_verification_email(
    *,
    name: str,
    verify_url: str,
    otp_code: str,
    ttl_minutes: int = 15,
) -> tuple[str, str, str]:
    """Tạo `(subject, html_body, text_body)` cho email xác thực đăng ký tài khoản Lexi."""
    safe_name = _html.escape(name or "bạn")
    safe_url = _html.escape(verify_url, quote=True)
    safe_code = _html.escape(otp_code)
    subject = f"[{otp_code}] Xác thực tài khoản Lexi Pháp luật Lao động"
    html_body = (
        '<div style="font-family:system-ui,-apple-system,sans-serif;max-width:520px;margin:0 auto;'
        'padding:24px;color:#161b20;background:#ffffff;border:1px solid #e2e7ec;border-radius:12px;">'
        '<h2 style="margin:0 0 12px;font-size:20px;">Xác thực địa chỉ email của bạn</h2>'
        f'<p style="margin:0 0 14px;line-height:1.6;">Chào <strong>{safe_name}</strong>,</p>'
        '<p style="margin:0 0 16px;line-height:1.6;">Cảm ơn bạn đã đăng ký tài khoản trên '
        "<strong>Lexi — Trợ lý Pháp luật Lao động</strong>. Vui lòng nhập mã xác thực bên dưới "
        "hoặc bấm nút để hoàn tất kích hoạt tài khoản:</p>"
        f'<div style="text-align:center;margin:20px 0;padding:14px;background:#f4f7fa;'
        "border:1px dashed #cbd5e1;border-radius:10px;font-size:28px;font-weight:700;"
        f'letter-spacing:6px;color:#18212b;">{safe_code}</div>'
        f'<p style="text-align:center;margin:20px 0;">'
        f'<a href="{safe_url}" style="display:inline-block;padding:11px 22px;background:#18212b;'
        'color:#ffffff;text-decoration:none;border-radius:8px;font-weight:600;">Xác thực tài khoản</a>'
        "</p>"
        f'<p style="margin:16px 0 0;font-size:12.5px;color:#5b6773;line-height:1.5;">'
        f"Mã và liên kết có hiệu lực trong {ttl_minutes} phút. Nếu bạn không thực hiện yêu cầu này, "
        "vui lòng bỏ qua email này.</p>"
        "</div>"
    )
    text_body = (
        f"Chào {name or 'bạn'},\n\n"
        f"Mã xác thực tài khoản Lexi của bạn là: {otp_code}\n"
        f"Hoặc mở liên kết sau để xác thực ngay: {verify_url}\n\n"
        f"Mã có hiệu lực trong {ttl_minutes} phút.\n"
    )
    return subject, html_body, text_body


def build_password_reset_email(
    *,
    name: str,
    reset_url: str,
    otp_code: str,
    ttl_minutes: int = 15,
) -> tuple[str, str, str]:
    """Tạo `(subject, html_body, text_body)` cho email khôi phục mật khẩu Lexi."""
    safe_name = _html.escape(name or "bạn")
    safe_url = _html.escape(reset_url, quote=True)
    safe_code = _html.escape(otp_code)
    subject = f"[{otp_code}] Đặt lại mật khẩu tài khoản Lexi"
    html_body = (
        '<div style="font-family:system-ui,-apple-system,sans-serif;max-width:520px;margin:0 auto;'
        'padding:24px;color:#161b20;background:#ffffff;border:1px solid #e2e7ec;border-radius:12px;">'
        '<h2 style="margin:0 0 12px;font-size:20px;">Yêu cầu đặt lại mật khẩu</h2>'
        f'<p style="margin:0 0 14px;line-height:1.6;">Chào <strong>{safe_name}</strong>,</p>'
        '<p style="margin:0 0 16px;line-height:1.6;">Chúng tôi nhận được yêu cầu đặt lại mật khẩu '
        "cho tài khoản Lexi của bạn. Nhập mã xác nhận dưới đây hoặc bấm nút để tạo mật khẩu mới:</p>"
        f'<div style="text-align:center;margin:20px 0;padding:14px;background:#f4f7fa;'
        "border:1px dashed #cbd5e1;border-radius:10px;font-size:28px;font-weight:700;"
        f'letter-spacing:6px;color:#18212b;">{safe_code}</div>'
        f'<p style="text-align:center;margin:20px 0;">'
        f'<a href="{safe_url}" style="display:inline-block;padding:11px 22px;background:#18212b;'
        'color:#ffffff;text-decoration:none;border-radius:8px;font-weight:600;">Đặt lại mật khẩu</a>'
        "</p>"
        f'<p style="margin:16px 0 0;font-size:12.5px;color:#5b6773;line-height:1.5;">'
        f"Mã và liên kết có hiệu lực trong {ttl_minutes} phút. Sau khi đổi mật khẩu, tất cả phiên "
        "đăng nhập cũ sẽ tự động đăng xuất để đảm bảo an toàn.</p>"
        "</div>"
    )
    text_body = (
        f"Chào {name or 'bạn'},\n\n"
        f"Mã đặt lại mật khẩu Lexi của bạn là: {otp_code}\n"
        f"Hoặc mở liên kết sau: {reset_url}\n\n"
        f"Mã có hiệu lực trong {ttl_minutes} phút.\n"
    )
    return subject, html_body, text_body


class AuthFlowError(Exception):
    """Lỗi nghiệp vụ xác thực có mã HTTP và mã lỗi máy đọc được."""

    def __init__(
        self,
        status_code: int,
        detail: str,
        *,
        code: str = "",
        extra: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(detail)
        self.status_code = int(status_code)
        self.detail = detail
        self.code = code
        self.extra = extra or {}

    def to_payload(self) -> dict[str, Any]:
        payload: dict[str, Any] = {"detail": self.detail}
        if self.code:
            payload["code"] = self.code
        payload.update(self.extra)
        return payload


class EmailPasswordAuthService:
    """Nghiệp vụ xác thực Email/Username + Mật khẩu + gửi mail Resend dùng chung cho FastAPI và stdlib."""

    def __init__(
        self,
        config: AuthConfig,
        *,
        email_sender: Callable[[str, dict[str, Any], str], dict[str, Any]] | None = None,
    ) -> None:
        self.config = config
        self.email_sender = email_sender
        self.login_limiter = AuthAttemptLimiter(max_attempts=8, window_seconds=900.0)
        self.mail_limiter = AuthAttemptLimiter(max_attempts=3, window_seconds=180.0)
        self._resend_cooldown: dict[str, float] = {}
        self._cooldown_lock = threading.Lock()

    def _check_mail_cooldown(self, key: str, cooldown_seconds: float = 60.0) -> None:
        now = time.monotonic()
        with self._cooldown_lock:
            last = self._resend_cooldown.get(key, 0.0)
            remain = cooldown_seconds - (now - last)
            if remain > 0:
                raise AuthFlowError(
                    429,
                    f"Vui lòng đợi {max(1, int(remain))} giây trước khi gửi lại email.",
                    code="COOLDOWN",
                    extra={"retry_after": max(1, int(remain))},
                )
            self._resend_cooldown[key] = now

    def _send_verification(self, db: Any, user: dict[str, Any], base_url: str) -> None:
        raw_token, token_hash, raw_code, code_hash = generate_one_time_bundle()
        db.create_email_token(
            user_id=user["id"],
            purpose="verify_email",
            token_hash=token_hash,
            code_hash=code_hash,
            ttl_seconds=DEFAULT_EMAIL_TOKEN_TTL_SECONDS,
        )
        verify_url = (
            f"{base_url.rstrip('/')}/api/auth/verify-email?token={urllib.parse.quote(raw_token)}"
        )
        subject, html_body, text_body = build_verification_email(
            name=user.get("name") or user.get("username") or user["email"],
            verify_url=verify_url,
            otp_code=raw_code,
            ttl_minutes=DEFAULT_EMAIL_TOKEN_TTL_SECONDS // 60,
        )
        send_resend_email(
            config=self.config,
            to_email=user["email"],
            subject=subject,
            html_body=html_body,
            text_body=text_body,
            sender=self.email_sender,
        )

    def _send_password_reset(self, db: Any, user: dict[str, Any], base_url: str) -> None:
        raw_token, token_hash, raw_code, code_hash = generate_one_time_bundle()
        db.create_email_token(
            user_id=user["id"],
            purpose="reset_password",
            token_hash=token_hash,
            code_hash=code_hash,
            ttl_seconds=DEFAULT_EMAIL_TOKEN_TTL_SECONDS,
        )
        reset_url = f"{base_url.rstrip('/')}/login?reset_token={urllib.parse.quote(raw_token)}"
        subject, html_body, text_body = build_password_reset_email(
            name=user.get("name") or user.get("username") or user["email"],
            reset_url=reset_url,
            otp_code=raw_code,
            ttl_minutes=DEFAULT_EMAIL_TOKEN_TTL_SECONDS // 60,
        )
        send_resend_email(
            config=self.config,
            to_email=user["email"],
            subject=subject,
            html_body=html_body,
            text_body=text_body,
            sender=self.email_sender,
        )

    def register(
        self,
        db: Any,
        *,
        username: str,
        email: str,
        password: str,
        name: str = "",
        base_url: str,
        user_agent: str = "",
        ip_address: str = "",
    ) -> tuple[dict[str, Any], dict[str, Any] | None]:
        """Đăng ký tài khoản mới. Trả `(payload, session_or_none)`."""
        retry = self.mail_limiter.check_retry_after(f"reg:{ip_address}")
        if retry is not None:
            raise AuthFlowError(
                429,
                "Bạn thao tác quá nhanh. Vui lòng thử lại sau ít phút.",
                code="RATE_LIMITED",
                extra={"retry_after": retry},
            )
        try:
            clean_username = validate_username(username)
            clean_email = validate_email_address(email)
            clean_password = validate_password_strength(password)
            check_email_access_policy(clean_email, config=self.config)
        except PermissionError as err:
            raise AuthFlowError(403, str(err), code="FORBIDDEN") from None
        except ValueError as err:
            raise AuthFlowError(422, str(err), code="INVALID_INPUT") from None

        if self.config.is_admin_email(clean_email):
            raise AuthFlowError(
                403, "Vui lòng đăng nhập quản trị bằng Google.", code="GOOGLE_ONLY_ACCOUNT"
            )
        pw_hash = hash_password(clean_password)
        need_verify = self.config.email_verification_required or self.config.resend_enabled
        try:
            user = db.create_local_user(
                username=clean_username,
                email=clean_email,
                password_hash=pw_hash,
                name=(name or clean_username).strip(),
                email_verified=not need_verify,
            )
        except ValueError as err:
            raise AuthFlowError(409, str(err), code="CONFLICT") from None

        self.mail_limiter.record(f"reg:{ip_address}")

        if need_verify:
            if not self.config.resend_enabled:
                raise AuthFlowError(
                    503,
                    "Hệ thống chưa cấu hình RESEND_API_KEY để gửi email xác thực.",
                    code="RESEND_NOT_CONFIGURED",
                )
            try:
                self._send_verification(db, user, base_url)
            except (RuntimeError, OSError, ValueError) as err:
                raise AuthFlowError(
                    502,
                    f"Đã tạo tài khoản nhưng gửi email xác thực thất bại: {err}",
                    code="EMAIL_SEND_FAILED",
                    extra={"email": user["email"]},
                ) from None
            with self._cooldown_lock:
                self._resend_cooldown[f"verify:{clean_email}"] = time.monotonic()
            return (
                {
                    "registered": True,
                    "authenticated": False,
                    "requires_verification": True,
                    "email": user["email"],
                    "message": (
                        f"Đã gửi mã xác thực 6 số và liên kết kích hoạt tới {user['email']}. "
                        "Vui lòng kiểm tra hộp thư (kể cả mục Thư rác)."
                    ),
                },
                None,
            )

        session = db.create_session(
            user["id"],
            ttl_seconds=self.config.session_ttl_seconds,
            user_agent=user_agent,
            ip_address=ip_address,
        )
        return (
            {
                "registered": True,
                "authenticated": True,
                "requires_verification": False,
                "user": user,
                "csrf_token": session["csrf_token"],
            },
            session,
        )

    def login(
        self,
        db: Any,
        *,
        identifier: str,
        password: str,
        remember: bool = True,
        user_agent: str = "",
        ip_address: str = "",
    ) -> tuple[dict[str, Any], dict[str, Any], int]:
        """Đăng nhập bằng Email hoặc Username + Mật khẩu. Trả `(payload, session, ttl_seconds)`."""
        clean_id = (identifier or "").strip().casefold()
        if not clean_id or not password:
            raise AuthFlowError(
                422, "Vui lòng nhập đầy đủ Email/Username và mật khẩu.", code="INVALID_INPUT"
            )

        ip_key = f"login_ip:{ip_address}"
        id_key = f"login_id:{clean_id}"
        for k in (ip_key, id_key):
            retry = self.login_limiter.check_retry_after(k)
            if retry is not None:
                raise AuthFlowError(
                    429,
                    "Bạn đăng nhập sai quá nhiều lần. Vui lòng thử lại sau ít phút.",
                    code="RATE_LIMITED",
                    extra={"retry_after": retry},
                )

        user = db.get_user_by_identifier(clean_id)
        if user is None:
            self.login_limiter.record(ip_key)
            self.login_limiter.record(id_key)
            raise AuthFlowError(
                401, "Email/Username hoặc mật khẩu không chính xác.", code="INVALID_CREDENTIALS"
            )

        if user["auth_provider"] == "local" and self.config.is_admin_email(user["email"]):
            raise AuthFlowError(
                403, "Vui lòng đăng nhập quản trị bằng Google.", code="GOOGLE_ONLY_ACCOUNT"
            )
        stored_hash = user.get("password_hash") or ""
        if not stored_hash:
            raise AuthFlowError(
                400,
                "Tài khoản này đang dùng đăng nhập Google. Bạn hãy bấm 'Tiếp tục với Google' hoặc chọn 'Quên mật khẩu' để tạo mật khẩu riêng.",
                code="GOOGLE_ONLY_ACCOUNT",
                extra={"email": user["email"]},
            )

        if not verify_password(password, stored_hash):
            self.login_limiter.record(ip_key)
            self.login_limiter.record(id_key)
            raise AuthFlowError(
                401, "Email/Username hoặc mật khẩu không chính xác.", code="INVALID_CREDENTIALS"
            )

        try:
            check_email_access_policy(user["email"], config=self.config)
        except PermissionError as err:
            raise AuthFlowError(403, str(err), code="FORBIDDEN") from None

        need_verify = self.config.email_verification_required or self.config.resend_enabled
        if need_verify and not user.get("email_verified"):
            raise AuthFlowError(
                403,
                "Email của bạn chưa được xác thực. Vui lòng nhập mã xác thực 6 số đã gửi qua email.",
                code="EMAIL_NOT_VERIFIED",
                extra={"email": user["email"]},
            )

        self.login_limiter.clear(ip_key)
        self.login_limiter.clear(id_key)
        db.touch_user_login(user["id"])
        ttl = self.config.session_ttl_seconds if remember else SHORT_SESSION_TTL_SECONDS
        session = db.create_session(
            user["id"],
            ttl_seconds=ttl,
            user_agent=user_agent,
            ip_address=ip_address,
        )
        safe_user = {k: v for k, v in user.items() if k != "password_hash"}
        return (
            {
                "authenticated": True,
                "user": safe_user,
                "csrf_token": session["csrf_token"],
            },
            session,
            ttl,
        )

    def verify_email_by_token(
        self,
        db: Any,
        *,
        token: str,
        user_agent: str = "",
        ip_address: str = "",
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Xác thực email qua link trong hộp thư và tự tạo phiên đăng nhập."""
        if not token or len(token) < 16:
            raise AuthFlowError(400, "Liên kết xác thực không hợp lệ.", code="INVALID_TOKEN")
        uid = db.consume_email_token_by_hash(
            purpose="verify_email", token_hash=hash_one_time_secret(token)
        )
        if not uid:
            raise AuthFlowError(
                400,
                "Liên kết xác thực đã hết hạn hoặc đã được sử dụng.",
                code="EXPIRED_TOKEN",
            )
        user = db.mark_email_verified(uid)
        if user is None:
            raise AuthFlowError(404, "Không tìm thấy tài khoản.", code="NOT_FOUND")
        db.touch_user_login(uid)
        session = db.create_session(
            uid,
            ttl_seconds=self.config.session_ttl_seconds,
            user_agent=user_agent,
            ip_address=ip_address,
        )
        return (
            {
                "verified": True,
                "authenticated": True,
                "user": user,
                "csrf_token": session["csrf_token"],
            },
            session,
        )

    def verify_email_by_code(
        self,
        db: Any,
        *,
        email: str,
        code: str,
        user_agent: str = "",
        ip_address: str = "",
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Xác thực email bằng mã OTP 6 số và tạo phiên đăng nhập."""
        clean_email = (email or "").strip().casefold()
        clean_code = (code or "").strip()
        if not clean_email or not re.fullmatch(r"\d{6}", clean_code):
            raise AuthFlowError(
                422, "Vui lòng nhập đúng email và mã xác thực 6 chữ số.", code="INVALID_CODE"
            )
        user = db.get_user_by_identifier(clean_email)
        if user is None:
            raise AuthFlowError(
                400, "Mã xác thực không hợp lệ hoặc đã hết hạn.", code="INVALID_CODE"
            )
        ok, msg = db.consume_email_token_by_code(
            user_id=user["id"],
            purpose="verify_email",
            code_hash=hash_one_time_secret(clean_code),
        )
        if not ok:
            raise AuthFlowError(400, msg, code="INVALID_CODE")
        verified_user = db.mark_email_verified(user["id"])
        db.touch_user_login(user["id"])
        session = db.create_session(
            user["id"],
            ttl_seconds=self.config.session_ttl_seconds,
            user_agent=user_agent,
            ip_address=ip_address,
        )
        return (
            {
                "verified": True,
                "authenticated": True,
                "user": verified_user,
                "csrf_token": session["csrf_token"],
            },
            session,
        )

    def resend_verification(
        self,
        db: Any,
        *,
        email: str,
        base_url: str,
        ip_address: str = "",
    ) -> dict[str, Any]:
        """Gửi lại email xác thực có kiểm soát cooldown 60 giây."""
        if not self.config.resend_enabled:
            raise AuthFlowError(
                503,
                "Hệ thống chưa cấu hình RESEND_API_KEY để gửi email xác thực.",
                code="RESEND_NOT_CONFIGURED",
            )
        try:
            clean_email = validate_email_address(email)
        except ValueError as err:
            raise AuthFlowError(422, str(err), code="INVALID_INPUT") from None

        self._check_mail_cooldown(f"verify:{clean_email}", 60.0)
        user = db.get_user_by_identifier(clean_email)
        if user is not None and not user.get("email_verified"):
            try:
                self._send_verification(db, user, base_url)
            except (RuntimeError, OSError, ValueError) as err:
                raise AuthFlowError(
                    502,
                    f"Không gửi được email xác thực qua Resend: {err}",
                    code="EMAIL_SEND_FAILED",
                ) from None
        return {
            "sent": True,
            "message": f"Nếu tài khoản {clean_email} đang chờ kích hoạt, mã xác thực mới đã được gửi.",
        }

    def forgot_password(
        self,
        db: Any,
        *,
        identifier: str,
        base_url: str,
        ip_address: str = "",
    ) -> dict[str, Any]:
        """Gửi mã & liên kết đặt lại mật khẩu qua Resend (chống lộ sự tồn tại tài khoản)."""
        if not self.config.resend_enabled:
            raise AuthFlowError(
                503,
                "Hệ thống chưa cấu hình RESEND_API_KEY để gửi email đặt lại mật khẩu.",
                code="RESEND_NOT_CONFIGURED",
            )
        clean_id = (identifier or "").strip().casefold()
        if not clean_id:
            raise AuthFlowError(
                422, "Vui lòng nhập email hoặc tên đăng nhập.", code="INVALID_INPUT"
            )

        self._check_mail_cooldown(f"reset:{ip_address}:{clean_id}", 60.0)
        user = db.get_user_by_identifier(clean_id)
        if user is not None:
            try:
                self._send_password_reset(db, user, base_url)
            except (RuntimeError, OSError, ValueError) as err:
                raise AuthFlowError(
                    502,
                    f"Không gửi được email đặt lại mật khẩu qua Resend: {err}",
                    code="EMAIL_SEND_FAILED",
                ) from None
        return {
            "sent": True,
            "message": "Nếu tài khoản tồn tại trong hệ thống, mã 6 số và liên kết đặt lại mật khẩu đã được gửi tới email đăng ký.",
        }

    def reset_password(
        self,
        db: Any,
        *,
        new_password: str,
        token: str = "",
        email: str = "",
        code: str = "",
    ) -> dict[str, Any]:
        """Đặt lại mật khẩu mới bằng token link hoặc cặp `(email, code)` và thu hồi phiên cũ."""
        try:
            clean_password = validate_password_strength(new_password)
        except ValueError as err:
            raise AuthFlowError(422, str(err), code="INVALID_INPUT") from None

        target_uid: str | None = None
        if token and token.strip():
            target_uid = db.consume_email_token_by_hash(
                purpose="reset_password", token_hash=hash_one_time_secret(token)
            )
            if not target_uid:
                raise AuthFlowError(
                    400,
                    "Liên kết đặt lại mật khẩu đã hết hạn hoặc không hợp lệ.",
                    code="INVALID_TOKEN",
                )
        else:
            clean_id = (email or "").strip().casefold()
            clean_code = (code or "").strip()
            if not clean_id or not re.fullmatch(r"\d{6}", clean_code):
                raise AuthFlowError(
                    422,
                    "Vui lòng nhập email/username và mã xác nhận 6 chữ số.",
                    code="INVALID_CODE",
                )
            user = db.get_user_by_identifier(clean_id)
            if user is None:
                raise AuthFlowError(
                    400, "Mã đặt lại mật khẩu không chính xác hoặc đã hết hạn.", code="INVALID_CODE"
                )
            ok, msg = db.consume_email_token_by_code(
                user_id=user["id"],
                purpose="reset_password",
                code_hash=hash_one_time_secret(clean_code),
            )
            if not ok:
                raise AuthFlowError(400, msg, code="INVALID_CODE")
            target_uid = user["id"]

        db.update_user_password(
            target_uid,
            hash_password(clean_password),
            mark_verified=True,
            revoke_sessions=True,
        )
        return {
            "reset": True,
            "message": "Đặt lại mật khẩu thành công. Bạn có thể đăng nhập bằng mật khẩu mới ngay bây giờ.",
        }
