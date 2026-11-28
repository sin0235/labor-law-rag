"""Sinh lớp CSS giao diện tối cho frontend từ các stylesheet giao diện sáng.

Mỗi khai báo màu (color, background, border, outline, box-shadow, fill, stroke, biến CSS)
được chép sang một rule có tiền tố ``:root[data-theme="dark"]``. Tiền tố cộng cùng một độ
ưu tiên (0,2,0) cho mọi selector và rule giữ nguyên thứ tự, nên quan hệ cascade giữa các rule
không đổi. Màu được đảo độ sáng (giữ sắc độ); riêng các vùng vốn đã nền đen (thanh điều hướng,
hero, sidebar, dải cuối trang, footer) giữ nguyên màu của giao diện sáng.

Chạy lại sau mỗi lần sửa CSS:
    python scripts/build_dark_theme.py          # ghi file
    python scripts/build_dark_theme.py --check  # báo lỗi nếu file đã sinh bị cũ
"""

from __future__ import annotations

import argparse
import colorsys
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CSS_DIR = ROOT / "frontend" / "static" / "css"
BUNDLES = {
    "theme-dark-home.css": ["home.css", "workspace.css", "lexi.css"],
    "theme-dark-document.css": ["document.css", "workspace.css", "lexi.css"],
}
PREFIX = ':root[data-theme="dark"]'
HEADER = (
    "/* File sinh tự động bởi scripts/build_dark_theme.py từ {sources}.\n"
    "   Không sửa tay; sửa CSS nguồn rồi chạy lại script. */\n"
)

# Vùng giữ nguyên màu: các khối vốn nền đen ở giao diện sáng.
DARK_REGION = re.compile(
    r"[.#](?:portal-nav|nav-|portal-hero|hero|on-dark|chat-sidebar|chatSidebar|sidebar-brand|"
    r"sidebar-logo|sidebar-auth|sidebar-user|sidebar-icon|sidebarAuth|sidebarPromptsCard|"
    r"history|ask-band|site-footer|footer|doc-topbar|doc-nav|wordmark|brand|paper-|btn-light|btn-ghost-dark|chip(?![\w-]))"
)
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


def invert(token: str) -> str:
    rgba = to_rgba(token)
    if rgba is None:
        return token
    r, g, b, a = rgba
    h, light, s = colorsys.rgb_to_hls(r, g, b)
    light = 0.055 + (1 - light) * 0.9
    r, g, b = (round(v * 255) for v in colorsys.hls_to_rgb(h, light, s))
    if a >= 0.999:
        return f"#{r:02x}{g:02x}{b:02x}"
    return f"rgb({r} {g} {b} / {round(a * 100, 1):g}%)"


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


def dark_value(prop: str, value: str) -> str:
    if prop == "box-shadow":
        shadows = split_top(value, ",")
        return ",".join(s if is_soft_shadow(s) else map_colors(s, invert) for s in shadows)
    return map_colors(value, invert)


def resolve_vars(value: str, tokens: dict[str, str]) -> str:
    for _ in range(4):
        new = VAR_RE.sub(lambda m: tokens.get(m.group(1), m.group(2) or m.group(0)), value)
        if new == value:
            break
        value = new
    return value


def prefix_selector(sel: str) -> str:
    sel = sel.strip()
    if re.match(r"html(?![\w-])", sel):
        return f'html[data-theme="dark"]:root{sel[4:]}'
    if sel.startswith(":root"):
        return f"{PREFIX}:root{sel[5:]}"
    return f"{PREFIX} {sel}"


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


def emit(items, tokens: dict[str, str], indent: str = "") -> list[str]:
    out: list[str] = []
    for prelude, body in items:
        if isinstance(body, list):
            inner = emit(body, tokens, indent + "  ")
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
        groups: dict[bool, list[str]] = {True: [], False: []}
        for sel in split_top(prelude, ","):
            if sel.strip():
                groups[bool(DARK_REGION.search(sel))].append(prefix_selector(sel))
        for keep, selectors in ((True, groups[True]), (False, groups[False])):
            if not selectors:
                continue
            lines = []
            for prop, val in decls:
                if keep or "on-dark" in prop:
                    new = resolve_vars(val, tokens)
                else:
                    new = dark_value(prop.lower(), val)
                lines.append(f"{prop}: {new};")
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
    for name, items in zip(sources, parsed, strict=True):
        lines.append(f"/* ---- {name} ---- */")
        lines.extend(emit(items, tokens))
    return "\n".join(lines) + "\n"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true", help="chỉ kiểm tra file đã sinh còn khớp")
    args = parser.parse_args()
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8")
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
        print("Cần chạy lại scripts/build_dark_theme.py: " + ", ".join(stale), file=sys.stderr)
        return 1
    print("Đã cập nhật: " + (", ".join(stale) if stale else "không có thay đổi"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
