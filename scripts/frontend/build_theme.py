"""Sinh lớp CSS cho hai chế độ sáng/tối của frontend từ các stylesheet nguồn.

CSS nguồn (home.css, workspace.css, document.css, lexi.css) có hai loại vùng: vùng nền sáng và
vùng nền đen (thanh điều hướng, hero, sidebar chat, dải cuối trang, footer). Script chép mọi
khai báo màu (color, background, border, outline, box-shadow, fill, stroke, biến CSS) sang:

- chế độ sáng ``:root:not([data-theme="dark"])``: đảo màu các vùng nền đen thành nền sáng;
- chế độ tối ``:root[data-theme="dark"]``: đảo màu các vùng nền sáng thành nền tối.

Nhờ vậy cả trang đổi nền theo chế độ. Hai tiền tố cùng cộng độ ưu tiên (0,2,0) cho mọi selector
và rule giữ nguyên thứ tự, nên quan hệ cascade giữa các rule không đổi. Đảo màu giữ sắc độ, chỉ
đổi độ sáng; bóng đổ mềm giữ nguyên. Tấm giấy minh họa (``.paper-*``) giữ màu ở cả hai chế độ.

Chạy lại sau mỗi lần sửa CSS:
    python scripts/frontend/build_theme.py          # ghi file
    python scripts/frontend/build_theme.py --check  # báo lỗi nếu file đã sinh bị cũ
"""

from __future__ import annotations

import argparse
import colorsys
import io
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
CSS_DIR = ROOT / "frontend" / "static" / "css"
BUNDLES = {
    "theme-home.css": ["home.css", "workspace.css", "lexi.css"],
    "theme-document.css": ["document.css", "workspace.css", "lexi.css"],
}
PREFIXES = {"light": ':root:not([data-theme="dark"])', "dark": ':root[data-theme="dark"]'}
HEADER = (
    "/* File sinh tự động bởi scripts/build_theme.py từ {sources}.\n"
    "   Không sửa tay; sửa CSS nguồn rồi chạy lại script. */\n"
)

# Các khối vốn nền đen trong CSS nguồn.
DARK_REGION = re.compile(
    r"[.#](?:portal-nav|nav-|portal-hero|hero|on-dark|chat-sidebar|chatSidebar|sidebar-brand|"
    r"sidebar-logo|sidebar-auth|sidebar-user|sidebar-icon|sidebarAuth|sidebarPromptsCard|"
    r"history|ask-band|site-footer|footer|doc-topbar|doc-nav|wordmark|brand|btn-light|btn-ghost-dark|chip(?![\w-]))"
)
# Giữ màu ở cả hai chế độ.
KEEP_REGION = re.compile(r"[.#]paper-")
COLOR_PROPS = {
    "color",
    "fill",
    "stroke",
    "box-shadow",
    "caret-color",
    "accent-color",
    "text-decoration",
    "text-decoration-color",
    "column-rule",
    "column-rule-color",
    "scrollbar-color",
}
COLOR_RE = re.compile(
    r"#[0-9a-fA-F]{8}\b|#[0-9a-fA-F]{6}\b|#[0-9a-fA-F]{3,4}\b|rgba?\([^()]*\)|(?<![\w-])(?:white|black)(?![\w-])"
)
LENGTH_RE = re.compile(r"(-?\d*\.?\d+)(px|rem|em)?\b")
VAR_RE = re.compile(r"var\(\s*(--[\w-]+)\s*(?:,\s*([^()]*))?\)")


def is_color_prop(prop: str) -> bool:
    return prop in COLOR_PROPS or prop.startswith(("background", "border", "outline", "--"))


def strip_comments(css: str) -> str:
    return re.sub(r"/\*.*?\*/", "", css, flags=re.DOTALL)


def split_top(text: str, sep: str) -> list[str]:
    """Tách theo ký tự phân cách ở cấp ngoài cùng (bỏ qua trong ngoặc và chuỗi)."""
    parts, depth, quote, start = [], 0, "", 0
    for i, ch in enumerate(text):
        if quote:
            if ch == quote and text[i - 1] != "\\":
                quote = ""
        elif ch in "\"'":
            quote = ch
        elif ch in "([":
            depth += 1
        elif ch in ")]":
            depth -= 1
        elif ch == sep and depth == 0:
            parts.append(text[start:i])
            start = i + 1
    parts.append(text[start:])
    return parts


def parse_blocks(css: str) -> list[tuple[str, object]]:
    """Trả danh sách (prelude, body); body là chuỗi khai báo hoặc danh sách con cho @media."""
    items: list[tuple[str, object]] = []
    i, n = 0, len(css)
    while i < n:
        j = i
        depth, quote = 0, ""
        while j < n:
            ch = css[j]
            if quote:
                if ch == quote:
                    quote = ""
            elif ch in "\"'":
                quote = ch
            elif ch == "(":
                depth += 1
            elif ch == ")":
                depth -= 1
            elif depth == 0 and ch in "{;":
                break
            j += 1
        if j >= n:
            break
        prelude = css[i:j].strip()
        if css[j] == ";":
            i = j + 1
            continue
        level, k = 1, j + 1
        while k < n and level:
            if css[k] == "{":
                level += 1
            elif css[k] == "}":
                level -= 1
            k += 1
        body = css[j + 1 : k - 1]
        if prelude.startswith(("@media", "@supports")):
            items.append((prelude, parse_blocks(body)))
        elif not prelude.startswith("@"):
            items.append((prelude, body))
        i = k
    return items


def to_rgba(token: str) -> tuple[float, float, float, float] | None:
    t = token.lower()
    if t == "white":
        return 1.0, 1.0, 1.0, 1.0
    if t == "black":
        return 0.0, 0.0, 0.0, 1.0
    if t.startswith("#"):
        h = t[1:]
        if len(h) in (3, 4):
            h = "".join(c * 2 for c in h)
        r, g, b = (int(h[x : x + 2], 16) / 255 for x in (0, 2, 4))
        a = int(h[6:8], 16) / 255 if len(h) == 8 else 1.0
        return r, g, b, a
    inner = t[t.index("(") + 1 : -1].replace("/", " ").replace(",", " ").split()
    if len(inner) < 3:
        return None
    try:
        r, g, b = (float(v.rstrip("%")) * (2.55 if v.endswith("%") else 1) / 255 for v in inner[:3])
        a = 1.0
        if len(inner) > 3:
            v = inner[3]
            a = float(v.rstrip("%")) / 100 if v.endswith("%") else float(v)
    except ValueError:
        return None
    return r, g, b, a


def _relight(token: str, floor: float, span: float) -> str:
    rgba = to_rgba(token)
    if rgba is None:
        return token
    r, g, b, a = rgba
    h, light, s = colorsys.rgb_to_hls(r, g, b)
    light = floor + (1 - light) * span
    r, g, b = (round(v * 255) for v in colorsys.hls_to_rgb(h, light, s))
    if a >= 0.999:
        return f"#{r:02x}{g:02x}{b:02x}"
    return f"rgb({r} {g} {b} / {round(a * 100, 1):g}%)"


def invert(token: str) -> str:
    """Nền sáng thành nền tối: trắng thành #0e0e0e, đen thành gần trắng."""
    return _relight(token, 0.055, 0.9)


def invert_to_light(token: str) -> str:
    """Nền đen thành nền sáng: đen thành gần #fafafa, trắng thành gần đen."""
    return _relight(token, 0.07, 0.91)


def map_colors(value: str, fn) -> str:
    # Không đụng vào url(...).
    pieces = re.split(r"(url\([^)]*\))", value)
    return "".join(
        p if p.startswith("url(") else COLOR_RE.sub(lambda m: fn(m.group(0)), p) for p in pieces
    )


def is_soft_shadow(shadow: str) -> bool:
    lengths = []
    for num, unit in LENGTH_RE.findall(re.sub(r"rgba?\([^)]*\)|#[0-9a-fA-F]+", "", shadow)):
        scale = 16 if unit in ("rem", "em") else 1
        lengths.append(abs(float(num)) * scale)
    return len(lengths) >= 3 and lengths[2] > 2


def dark_value(prop: str, value: str, fn=invert) -> str:
    if prop == "box-shadow":
        shadows = split_top(value, ",")
        return ",".join(s if is_soft_shadow(s) else map_colors(s, fn) for s in shadows)
    return map_colors(value, fn)


def resolve_vars(value: str, tokens: dict[str, str]) -> str:
    for _ in range(4):
        new = VAR_RE.sub(lambda m: tokens.get(m.group(1), m.group(2) or m.group(0)), value)
        if new == value:
            break
        value = new
    return value


def prefix_selector(sel: str, mode: str = "dark") -> str:
    sel, prefix = sel.strip(), PREFIXES[mode]
    if re.match(r"html(?![\w-])", sel):
        return f"html{prefix[5:]}:root{sel[4:]}"
    if sel.startswith(":root"):
        return f"{prefix}:root{sel[5:]}"
    return f"{prefix} {sel}"


def classify(sel: str) -> str:
    if KEEP_REGION.search(sel):
        return "keep"
    return "dark" if DARK_REGION.search(sel) else "normal"


def convert(prop: str, val: str, region: str, mode: str, tokens: dict[str, str]) -> str:
    on_dark = "on-dark" in prop
    if mode == "dark":
        if region == "normal" and not on_dark:
            return dark_value(prop.lower(), val)
        return resolve_vars(val, tokens)
    if region == "dark":
        return dark_value(prop.lower(), resolve_vars(val, tokens), invert_to_light)
    if region == "normal" and on_dark:
        return dark_value(prop.lower(), val, invert_to_light)
    return val


def collect_tokens(items, tokens: dict[str, str]) -> None:
    for prelude, body in items:
        if isinstance(body, list):
            continue
        if not all(
            s.strip() in (":root", "html", "body", ".lx", "body.lx")
            for s in split_top(prelude, ",")
        ):
            continue
        for decl in split_top(body, ";"):
            if ":" in decl:
                prop, val = decl.split(":", 1)
                if prop.strip().startswith("--"):
                    tokens[prop.strip()] = val.strip()


def emit(items, tokens: dict[str, str], mode: str = "dark", indent: str = "") -> list[str]:
    out: list[str] = []
    for prelude, body in items:
        if isinstance(body, list):
            inner = emit(body, tokens, mode, indent + "  ")
            if inner:
                out.append(f"{indent}{prelude} {{")
                out.extend(inner)
                out.append(f"{indent}}}")
            continue
        if "data-theme" in prelude:
            continue
        decls = []
        for decl in split_top(body, ";"):
            if ":" not in decl:
                continue
            prop, val = decl.split(":", 1)
            prop, val = prop.strip(), " ".join(val.split())
            if is_color_prop(prop.lower()):
                decls.append((prop, val))
        if not decls:
            continue
        groups: dict[str, list[str]] = {"keep": [], "dark": [], "normal": []}
        for sel in split_top(prelude, ","):
            if sel.strip():
                groups[classify(sel)].append(prefix_selector(sel, mode))
        for region, selectors in groups.items():
            if not selectors:
                continue
            lines = [f"{prop}: {convert(prop, val, region, mode, tokens)};" for prop, val in decls]
            out.append(f"{indent}{', '.join(selectors)} {{ {' '.join(lines)} }}")
    return out


def build(sources: list[str]) -> str:
    parsed = [
        parse_blocks(strip_comments((CSS_DIR / name).read_text(encoding="utf-8")))
        for name in sources
    ]
    tokens: dict[str, str] = {}
    for items in parsed:
        collect_tokens(items, tokens)
    lines = [HEADER.format(sources=", ".join(sources))]
    for mode in ("light", "dark"):
        for name, items in zip(sources, parsed, strict=True):
            lines.append(f"/* ---- {mode}: {name} ---- */")
            lines.extend(emit(items, tokens, mode))
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").splitlines()[0])
    parser.add_argument("--check", action="store_true", help="chỉ kiểm tra file đã sinh còn khớp")
    args = parser.parse_args()
    if isinstance(sys.stdout, io.TextIOWrapper):
        sys.stdout.reconfigure(encoding="utf-8")
    if isinstance(sys.stderr, io.TextIOWrapper):
        sys.stderr.reconfigure(encoding="utf-8")
    stale = []
    for target, sources in BUNDLES.items():
        content = build(sources)
        path = CSS_DIR / target
        current = path.read_text(encoding="utf-8") if path.exists() else ""
        if current != content:
            stale.append(target)
            if not args.check:
                path.write_text(content, encoding="utf-8", newline="\n")
    if args.check and stale:
        print("Cần chạy lại scripts/frontend/build_theme.py: " + ", ".join(stale), file=sys.stderr)
        return 1
    print("Đã cập nhật: " + (", ".join(stale) if stale else "không có thay đổi"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
