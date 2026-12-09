# ==============================================================================
# SCRIPT_ID: tools_skill_kb
# DESCRIPTION: Base de conocimiento de skills "con respaldo": parsea el formato
#   de skill de AtlasGeo (frontmatter + secciones + fuentes citadas), lo VALIDA
#   (cada cifra con su fuente, fechas, minimo de fuentes, estandares/papers) y
#   lo sincroniza con el cerebro BASE como nodos `skill` buscables. Un skill que
#   no pasa la validacion no entra al cerebro.
# INPUTS: {"root": "carpeta de skills", "files": "list[Path]"}
# OUTPUTS: {"issues": "list[Issue]", "synced": "list[str]"}
# DEPENDENCIES: [stdlib, atlasgeo_ai.brain]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

REQUIRED_KEYS = ("name", "description", "version", "actualizado", "revisar_antes", "confianza", "areas")
CONFIDENCE = ("alta", "media", "baja")
REQUIRED_SECTIONS = (
    "Cuándo usar", "Flujo recomendado", "Parámetros y criterios",
    "Errores frecuentes", "Validación", "Fuentes",
)
# Formato "instruccion para el LLM": no bloquean, pero una skill nueva debe traerlas.
RECOMMENDED_SECTIONS = ("Antes de empezar", "Reglas duras", "Qué reportar al usuario")
# Las skills describen el METODO, no un programa: nombrar un software las ata a el.
# Nombres de software que una skill no deberia mencionar (heuristica; amplia la lista aqui, no la regex).
SOFTWARE_NAMES: tuple[str, ...] = (
    "QGIS", "PyQGIS", "ArcGIS", "ArcPy", "ArcMap", "ENVI", "IDL", "SNAP", "Metashape", "Global Mapper",
)
# Unidades que convierten un numero en "cifra" que exige fuente [F#] o la marca de criterio practico.
NUMBER_UNITS: tuple[str, ...] = (
    "%", "m", "cm", "mm", "km", "°", "px", "pts?", "puntos", "veces", "x", "×", "iteraciones", "MB", "GB",
)
_SOFTWARE_RE = re.compile(r"\b(" + "|".join(re.escape(n) for n in SOFTWARE_NAMES) + r")\b")
SOURCE_TYPES = ("estandar", "paper", "doc-oficial", "libro", "guia")
STRONG_TYPES = {"estandar", "paper", "doc-oficial", "libro"}   # una skill necesita al menos una fuente fuerte
MIN_SOURCES = 3
PRACTICAL_MARK = "(criterio práctico)"                         # honestidad: cifra sin fuente primaria

_FRONT_RE = re.compile(r"\A---\s*\n(.*?)\n---\s*\n", re.DOTALL)
NON_SKILL_FILES = frozenset({"README.MD", "CONTRIBUTING.MD", "SKILLS.MD"})   # .md de una carpeta de skills que no son skills
_REF_RE = re.compile(r"\[F(\d+)\]")
_SRC_LINE_RE = re.compile(
    r"^\s*-?\s*\[F(?P<n>\d+)\]\s*(?P<text>.+?)\s*$", re.MULTILINE)
_SECTION_RE = re.compile(r"^##\s+(.+?)\s*$", re.MULTILINE)
_NUMBER_RE = re.compile(
    r"(?<![\w.])\d+(?:[.,]\d+)?\s*(?:" + "|".join(u if u == "pts?" else re.escape(u) for u in NUMBER_UNITS) + r")?",
    re.IGNORECASE,
)


@dataclass
class Issue:
    level: str          # "error" | "warn"
    code: str
    message: str
    file: str = ""

    def __str__(self) -> str:
        return f"[{self.level}] {self.file}: {self.code} — {self.message}"


@dataclass
class Skill:
    path: Path
    meta: dict[str, Any]
    body: str
    sections: dict[str, str] = field(default_factory=dict)
    sources: dict[int, str] = field(default_factory=dict)


# ----------------------------------------------------------------- parseo


def _parse_frontmatter(raw: str) -> dict[str, Any]:
    """YAML minimo (sin dependencias): clave: valor, listas [a, b] y bloques '>' plegados."""
    meta: dict[str, Any] = {}
    key: str | None = None
    for line in raw.splitlines():
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        m = re.match(r"^([A-Za-z_][\w-]*)\s*:\s*(.*)$", line)
        if m and not line.startswith((" ", "\t")):
            key, val = m.group(1), m.group(2).strip()
            if val in (">", "|", ">-", "|-"):
                meta[key] = ""
            elif val.startswith("[") and val.endswith("]"):
                meta[key] = [v.strip().strip("'\"") for v in val[1:-1].split(",") if v.strip()]
            else:
                meta[key] = val.strip("'\"")
        elif key is not None:
            item = line.strip()
            cur = meta.get(key)
            # Lista de bloque ("areas:" y debajo "- a"): cada "- x" es un elemento, no texto a concatenar.
            if item.startswith("- ") or item == "-":
                if cur == "" or isinstance(cur, list):
                    meta[key] = [*(cur or []), item[1:].strip().strip("'\"")]
                    continue
            if isinstance(cur, str):
                meta[key] = (cur + " " + item).strip()
    return meta


def _as_list(value: Any) -> list[str]:
    """Normaliza un campo del frontmatter a lista de textos (acepta 'a, b' o ['a', 'b'])."""
    if value is None or value == "":
        return []
    items = value if isinstance(value, list) else re.split(r"[,;]", str(value))
    return [str(v).strip() for v in items if str(v).strip() and str(v).strip() != "-"]


def frontmatter(text: str) -> dict[str, Any]:
    """Frontmatter YAML simple de una skill ({} si no tiene)."""
    m = _FRONT_RE.match(text)
    return _parse_frontmatter(m.group(1)) if m else {}


def parse_skill(path: Path) -> Skill:
    raw = Path(path).read_text(encoding="utf-8-sig")   # tolera BOM (editores de Windows)
    m = _FRONT_RE.match(raw)
    meta = _parse_frontmatter(m.group(1)) if m else {}
    body = raw[m.end():] if m else raw
    heads = list(_SECTION_RE.finditer(body))
    sections: dict[str, str] = {}
    for i, h in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(body)
        sections[h.group(1).strip()] = body[h.end():end]
    sources: dict[int, str] = {}
    for mm in _SRC_LINE_RE.finditer(sections.get("Fuentes", "")):
        sources[int(mm.group("n"))] = mm.group("text")
    return Skill(Path(path), meta, body, sections, sources)


# ------------------------------------------------------------- validacion


def _parse_date(s: str) -> date | None:
    try:
        return date.fromisoformat(str(s).strip())
    except ValueError:
        return None


def validate_skill(path: Path, today: date | None = None) -> list[Issue]:
    today = today or date.today()
    f = Path(path).name
    sk = parse_skill(path)
    out: list[Issue] = []

    def err(code: str, msg: str) -> None:
        out.append(Issue("error", code, msg, f))

    def warn(code: str, msg: str) -> None:
        out.append(Issue("warn", code, msg, f))

    if not sk.meta:
        err("sin_frontmatter", "falta el bloque YAML inicial (---)")
        return out
    for k in REQUIRED_KEYS:
        if not sk.meta.get(k):
            err("falta_clave", f"frontmatter sin '{k}'")
    if sk.meta.get("confianza") and sk.meta["confianza"] not in CONFIDENCE:
        err("confianza_invalida", f"'confianza' debe ser {CONFIDENCE}")
    upd, rev = _parse_date(sk.meta.get("actualizado", "")), _parse_date(sk.meta.get("revisar_antes", ""))
    if sk.meta.get("actualizado") and upd is None:
        err("fecha_invalida", "'actualizado' debe ser AAAA-MM-DD")
    if sk.meta.get("revisar_antes") and rev is None:
        err("fecha_invalida", "'revisar_antes' debe ser AAAA-MM-DD")
    if upd and rev and rev <= upd:
        err("fecha_incoherente", "'revisar_antes' debe ser posterior a 'actualizado'")
    if rev and rev < today:
        warn("vencida", f"la skill debia revisarse antes de {rev}")
    desc = str(sk.meta.get("description", ""))
    if desc and len(desc) < 80:
        warn("descripcion_corta", "la descripcion debe indicar cuando activarla (>= 80 caracteres)")

    for sec in REQUIRED_SECTIONS:
        if sec not in sk.sections:
            err("falta_seccion", f"falta la seccion '## {sec}'")
        elif len(sk.sections[sec].strip()) < 30:
            warn("seccion_vacia", f"la seccion '## {sec}' casi no tiene contenido")

    for sec in RECOMMENDED_SECTIONS:
        if sec not in sk.sections:
            warn("falta_seccion_recomendada", f"falta la seccion '## {sec}' (formato de instruccion para el LLM)")
    prose = sk.body.replace(sk.sections.get("Fuentes", ""), "")
    named = sorted({m.group(1) for m in _SOFTWARE_RE.finditer(prose)})
    if named and str(sk.meta.get("menciona_software", "")).lower() != "true":
        warn("software_especifico", f"nombra software concreto ({', '.join(named)}); describe el metodo, no el programa")

    if len(sk.sources) < MIN_SOURCES:
        err("pocas_fuentes", f"hay {len(sk.sources)} fuentes; se requieren >= {MIN_SOURCES}")
    strong = 0
    for n, text in sk.sources.items():
        if not re.search(r"https?://\S+", text):
            err("fuente_sin_url", f"[F{n}] sin URL")
        if not re.search(r"verificado:\s*\d{4}-\d{2}-\d{2}", text):
            err("fuente_sin_verificacion", f"[F{n}] sin 'verificado: AAAA-MM-DD'")
        t = re.search(r"tipo:\s*([a-z-]+)", text)
        if not t or t.group(1) not in SOURCE_TYPES:
            err("fuente_sin_tipo", f"[F{n}] requiere 'tipo: {'|'.join(SOURCE_TYPES)}'")
        elif t.group(1) in STRONG_TYPES:
            strong += 1
    if sk.sources and strong == 0:
        err("sin_fuente_fuerte", "se requiere al menos una fuente de tipo estandar/paper/doc-oficial/libro")

    # citas: toda [Fn] usada existe y toda fuente se usa
    body_wo_sources = sk.body.replace(sk.sections.get("Fuentes", ""), "")
    used = {int(n) for n in _REF_RE.findall(body_wo_sources)}
    for n in sorted(used - set(sk.sources)):
        err("cita_sin_fuente", f"[F{n}] se cita pero no esta definida en '## Fuentes'")
    for n in sorted(set(sk.sources) - used):
        warn("fuente_sin_uso", f"[F{n}] esta definida pero nunca se cita en el texto")

    # cifras de la seccion de parametros: cada fila de tabla y cada parrafo con numeros necesita [Fn]
    # (en cualquier punto del parrafo) o la marca honesta de criterio practico.
    section = sk.sections.get("Parámetros y criterios", "")
    for block in re.split(r"\n\s*\n", section):
        lines = [ln.rstrip() for ln in block.splitlines() if ln.strip()]
        if not lines:
            continue
        if lines[0].lstrip().startswith("|"):
            units = [ln for ln in lines if not re.fullmatch(r"\s*\|[\s|:-]+\|\s*", ln)]
            units = units[1:]                                   # la primera fila es el encabezado
        else:
            units = [" ".join(lines)]
        for u in units:
            if u.lstrip().startswith(("#", ">")):
                continue
            if _NUMBER_RE.search(u) and not _REF_RE.search(u) and PRACTICAL_MARK not in u:
                err("cifra_sin_fuente", f"cifra sin [F#] ni '{PRACTICAL_MARK}': {u.strip()[:90]}")
    return out


def iter_skill_files(root: Path) -> list[Path]:
    """Skills con el formato de respaldo (tienen 'revisar_antes' en el frontmatter)."""
    files = []
    for p in sorted(Path(root).rglob("*.md")):
        if p.name.upper() in NON_SKILL_FILES:
            continue
        # Archivo completo: un frontmatter largo (>1500 chars) ya no deja la skill fuera.
        try:
            text = p.read_text(encoding="utf-8-sig", errors="replace")
        except OSError:
            continue
        m = _FRONT_RE.match(text)
        if m and "revisar_antes" in m.group(1):
            files.append(p)
    return files


def validate_dir(root: Path, today: date | None = None) -> list[Issue]:
    issues: list[Issue] = []
    for p in iter_skill_files(root):
        issues.extend(validate_skill(p, today))
    return issues


# --------------------------------------------------------- cerebro BASE


def sync_to_brain(root: Path, brain: Any | None = None, today: date | None = None) -> dict[str, Any]:
    """Sube al cerebro (capa de escritura) cada skill VALIDA como nodo `skill` + concepto por area.

    Una skill con errores no se sincroniza. Devuelve {synced, skipped, issues}."""
    from atlasgeo_ai.brain import get_brain
    from atlasgeo_ai.brain.store import slugify

    brain = brain or get_brain()
    # Las skills respaldadas son conocimiento del desarrollador: van al BASE cuando es escribible (modo desarrollo);
    # si no, al cerebro de aprendizaje.
    layer = "base" if brain.base.writable else "learning"
    synced: list[str] = []
    skipped: list[dict[str, Any]] = []
    files = iter_skill_files(root)
    for p in files:
        issues = validate_skill(p, today)
        errors = [i for i in issues if i.level == "error"]
        if errors:
            skipped.append({"file": p.name, "errors": [str(i) for i in errors]})
            continue
        sk = parse_skill(p)
        name = sk.meta["name"]
        areas = _as_list(sk.meta.get("areas"))
        software = _as_list(sk.meta.get("software"))
        rel = p.relative_to(root).as_posix()
        node = brain.add(
            "skill", name, node_id=f"skill:{slugify(name)}", summary=sk.meta.get("description", "")[:300],
            body=sk.body, tags=[*areas, *software, "skill-respaldada", f"confianza-{sk.meta['confianza']}"],
            source=f"builtin_skills/{rel}", layer=layer,
            meta={"version": sk.meta["version"], "actualizado": sk.meta["actualizado"],
                  "revisar_antes": sk.meta["revisar_antes"], "confianza": sk.meta["confianza"],
                  "fuentes": len(sk.sources)},
        )
        for area in areas:
            cid = f"concept:{slugify('area_' + area)}"
            if brain.layer(layer).get_node(cid) is None:
                brain.add("concept", f"Área: {area}", node_id=cid, summary=f"Conocimiento de {area}", tags=["area", area],
                          layer=layer)
            brain.link(node["id"], cid, "part_of", accumulate=False, layer=layer)
        synced.append(name)
    pruned = _prune_missing_skills(root, brain, layer) if files else []
    return {"synced": synced, "skipped": skipped, "pruned": pruned}


def _prune_missing_skills(root: Path, brain: Any, layer: str = "base") -> list[str]:
    """Borra del cerebro los nodos `skill` cuyo archivo origen ya no existe.

    Solo actua sobre la capa BASE (el desarrollador que entrena): en una instalacion del paquete la capa de
    escritura es APRENDIZAJE y ahi no se toca nada. Una skill que sigue existiendo pero hoy no
    valida NO se poda (su archivo existe)."""
    store = brain.layer(layer)
    if getattr(store, "layer", "") != "base":
        return []
    prefix = "builtin_skills/"
    pruned: list[str] = []
    for node in list(store.nodes(type="skill")):
        src = str(node.get("source", ""))
        if not src.startswith(prefix):
            continue
        if (Path(root) / src[len(prefix):]).is_file():
            continue
        if store.delete_node(node["id"]):
            pruned.append(node["id"])
    return pruned
