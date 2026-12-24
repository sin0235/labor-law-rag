import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).parents[2]
FRONTEND = ROOT / "frontend"


def _builder():
    spec = importlib.util.spec_from_file_location(
        "build_theme", ROOT / "scripts" / "frontend" / "build_theme.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_generated_theme_matches_source_stylesheets() -> None:
    builder = _builder()
    for target, sources in builder.BUNDLES.items():
        generated = (builder.CSS_DIR / target).read_text(encoding="utf-8")
        assert generated == builder.build(sources), (
            f"{target} cũ, chạy lại scripts/frontend/build_theme.py"
        )


def test_theme_inverts_each_region_per_mode() -> None:
    builder = _builder()
    assert builder.invert("#ffffff") == "#0e0e0e"
    assert builder.invert("rgb(0 0 0 / 50%)") == "rgb(244 244 244 / 50%)"
    assert builder.map_colors("var(--lx-black)", builder.invert) == "var(--lx-black)"
    assert builder.prefix_selector(".lx .btn") == ':root[data-theme="dark"] .lx .btn'
    assert builder.prefix_selector("html") == 'html[data-theme="dark"]:root'
    assert builder.prefix_selector(".lx .btn", "light") == (
        ':root:not([data-theme="dark"]) .lx .btn'
    )
    assert builder.invert_to_light("#000000") == "#fafafa"
    css = (
        ".lx .portal-nav a { color: var(--lx-on-dark); } .lx .catalog-row { color: #000; }"
        " .lx .paper-sheet { background: #fff; }"
    )
    tokens = {"--lx-on-dark": "#f4f4f5"}
    # Chế độ tối: vùng nền sáng đảo màu, vùng nền đen và tấm giấy giữ nguyên.
    assert builder.emit(builder.parse_blocks(css), tokens, "dark") == [
        ':root[data-theme="dark"] .lx .portal-nav a { color: #f4f4f5; }',
        ':root[data-theme="dark"] .lx .catalog-row { color: #f4f4f4; }',
        ':root[data-theme="dark"] .lx .paper-sheet { background: #fff; }',
    ]
    # Chế độ sáng: vùng nền đen (thanh điều hướng) chuyển sang nền sáng, chữ tối.
    light = builder.emit(builder.parse_blocks(css), tokens, "light")
    assert light[0].startswith(':root:not([data-theme="dark"]) .lx .portal-nav a { color: #1')
    assert light[1] == ':root:not([data-theme="dark"]) .lx .catalog-row { color: #000; }'


def test_pages_load_theme_script_first_and_theme_stylesheet_last() -> None:
    for page, theme_css in (
        ("index.html", "theme-home.css"),
        ("document.html", "theme-document.css"),
    ):
        html = (FRONTEND / page).read_text(encoding="utf-8")
        head = html.split("</head>", 1)[0]
        stylesheets = re.findall(r'rel="stylesheet" href="([^"]+)"', head)
        assert '<script src="/static/js/theme.js"></script>' in head
        assert head.index("theme.js") < head.index('rel="stylesheet"')
        assert stylesheets[-1].startswith(f"/static/css/{theme_css}")
        assert html.count("data-theme-toggle") == 2
