import importlib.util
import re
from pathlib import Path

ROOT = Path(__file__).parents[2]
FRONTEND = ROOT / "frontend"


def _builder():
    spec = importlib.util.spec_from_file_location(
        "build_dark_theme", ROOT / "scripts" / "build_dark_theme.py"
    )
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_generated_dark_theme_matches_light_stylesheets() -> None:
    builder = _builder()
    for target, sources in builder.BUNDLES.items():
        generated = (builder.CSS_DIR / target).read_text(encoding="utf-8")
        assert generated == builder.build(sources), (
            f"{target} cũ, chạy lại scripts/build_dark_theme.py"
        )


def test_dark_theme_keeps_cascade_and_dark_regions() -> None:
    builder = _builder()
    assert builder.invert("#ffffff") == "#0e0e0e"
    assert builder.invert("rgb(0 0 0 / 50%)") == "rgb(244 244 244 / 50%)"
    assert builder.map_colors("var(--lx-black)", builder.invert) == "var(--lx-black)"
    assert builder.prefix_selector(".lx .btn") == ':root[data-theme="dark"] .lx .btn'
    assert builder.prefix_selector("html") == 'html[data-theme="dark"]:root'
    lines = builder.emit(
        builder.parse_blocks(
            ".lx .portal-nav a { color: var(--lx-on-dark); } .lx .catalog-row { color: #000; }"
        ),
        {"--lx-on-dark": "#f4f4f5"},
    )
    assert lines == [
        ':root[data-theme="dark"] .lx .portal-nav a { color: #f4f4f5; }',
        ':root[data-theme="dark"] .lx .catalog-row { color: #f4f4f4; }',
    ]


def test_pages_load_theme_script_first_and_dark_stylesheet_last() -> None:
    for page, dark_css in (
        ("index.html", "theme-dark-home.css"),
        ("document.html", "theme-dark-document.css"),
    ):
        html = (FRONTEND / page).read_text(encoding="utf-8")
        head = html.split("</head>", 1)[0]
        stylesheets = re.findall(r'rel="stylesheet" href="([^"]+)"', head)
        assert '<script src="/static/js/theme.js"></script>' in head
        assert head.index("theme.js") < head.index('rel="stylesheet"')
        assert stylesheets[-1].startswith(f"/static/css/{dark_css}")
        assert html.count("data-theme-toggle") == 2
