"""Tests del motor de plantillas Jinja2 de la WebUI (Fase 1)."""

from __future__ import annotations

from pathlib import Path

from atlasgeo_ai.views.webui import templates


def test_templates_dir_existe():
    assert templates.TEMPLATES_DIR.is_dir()


def test_autoescape_escapa_html_en_plantilla(tmp_path: Path):
    tpl = tmp_path / "xss.html"
    tpl.write_text("<p title=\"{{ payload }}\">{{ payload }}</p>", encoding="utf-8")

    env = templates.create_environment(tmp_path)
    rendered = env.get_template("xss.html").render(payload='<script>alert("xss")</script>')

    assert "<script>" not in rendered
    assert "&lt;script&gt;alert(&#34;xss&#34;)&lt;/script&gt;" in rendered


def test_helpers_html_no_se_doble_escapan_y_escapan_argumentos(tmp_path: Path):
    tpl = tmp_path / "helpers.html"
    tpl.write_text(
        "{{ badge(True) }}|{{ code(bad) }}|{{ empty(bad) }}|{{ icons_svg('dashboard') }}|"
        "{{ filter_input('#tbl', bad) }}|{{ edit_btn('ws', bad) }}|{{ counts_str({bad: 2}) }}",
        encoding="utf-8",
    )

    env = templates.create_environment(tmp_path)
    rendered = env.get_template("helpers.html").render(bad='<img src=x onerror=alert(1)>')

    assert '<span class="badge ok">activo</span>' in rendered
    assert '<code>&lt;img src=x onerror=alert(1)&gt;</code>' in rendered
    assert '<div class="empty">&lt;img src=x onerror=alert(1)&gt;</div>' in rendered
    assert '<span class="material-symbols-outlined">dashboard</span>' in rendered
    assert '<img src=x onerror=alert(1)>' not in rendered
    assert "&lt;img src=x onerror=alert(1)&gt;:2" in rendered


def test_render_template_delega_en_entorno_global(monkeypatch, tmp_path: Path):
    tpl = tmp_path / "hello.html"
    tpl.write_text("<span>{{ name }}</span>", encoding="utf-8")

    monkeypatch.setattr(templates, "_ENV", templates.create_environment(tmp_path))

    assert templates.render_template("hello.html", name="Atlas<Geo>") == "<span>Atlas&lt;Geo&gt;</span>"


def test_vistas_sin_style_inline_y_css_enlazados_en_index():
    webui_dir = Path(__file__).resolve().parent.parent
    for py_file in sorted((webui_dir / "views").glob("*.py")):
        src = py_file.read_text(encoding="utf-8")
        assert "<style" not in src.lower(), f"{py_file.name} aun contiene <style> inline"

    index_html = (webui_dir / "static" / "index.html").read_text(encoding="utf-8")
    view_css = sorted((webui_dir / "static" / "css" / "views").glob("*.css"))
    assert view_css, "faltan las hojas CSS por vista en static/css/views/"
    for css_file in view_css:
        href = f"/static/css/views/{css_file.name}"
        assert href in index_html, f"{href} no esta enlazado en index.html"
