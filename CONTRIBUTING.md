> [Espanish](/docs/i18n/es/CONTRIBUTING.es.md) | **English**

# Contributing to AtlasGeo AI

Thanks for wanting to help. This guide explains how AtlasGeo AI works, how to prepare your environment, and what we expect from a change. If anything is unclear, open an issue before getting started.

## AtlasGeo AI in Two Minutes

AtlasGeo AI is an **MCP gateway**: a single connection between your LLM client (Claude, Codex, Antigravity, Gemini, opencode) and GIS and remote sensing software. The main idea is to **use fewer tokens**: the LLM uses existing tools and only writes code when none of them can do the job.

```text
LLM client ── MCP (stdio) ──► relay ──► shared daemon (atlasgeo-gateway) ──► MCP backends
                                          │                                    QGIS · ArcGIS Pro · ENVI · LiDAR
                                          ├─ router, retries, circuit breaker   PostGIS · SpatiaLite · Metashape · …
                                          ├─ local tools (memory, workspaces)
                                          └─ brain (knowledge graph)
```

| Component | Location | What it does |
|---|---|---|
| **Gateway and daemon** | `atlasgeo_ai/gateway/` | One daemon serves all windows; each window (relay) is a session with its own workspace. |
| **MCP backends** | `atlasgeo_ai/builtin_mcps/` | One server per software package. Each tool has a strict JSON Schema. |
| **Brain** | `atlasgeo_ai/brain/`, `atlasgeo_ai/brain_base/` | A JSONL graph with two layers: **BASE** (skills and documents only, shipped with the package) and **LEARNING** (what each user learns, in `~/.atlasgeo`). |
| **Skills** | `atlasgeo_ai/builtin_skills/` | Procedures with cited sources, validated with `atlasgeo skill validate`. |
| **Sandbox** | `atlasgeo_ai/executor/` | Validates LLM-generated scripts with AST before running or saving them. |
| **CLI and panel** | `atlasgeo_ai/views/` | `atlasgeo` (deterministic, no LLM) and the local web panel (`atlasgeo ui`). |

### Workspaces

A **workspace** is the folder for a project. Each LLM session must choose or create one before using other tools, so nothing is saved outside it. For example:

```bash
# 1. Create a workspace (the UTM zone is used for metric calculations)
atlasgeo workspace create demo --path D:/proyectos/demo --utm 18S

# 2. Copy data into it: AtlasGeo catalogs vectors, rasters, databases, documents, and more
atlasgeo workspace put demo capas.gpkg ortofoto.tif

# 3. Check it
atlasgeo workspace list
atlasgeo workspace files demo
```

In your LLM client, you can specify the workspace by writing `/demo` (or `//demo`) anywhere in your message; the LLM selects it with the `workspace_select` tool. If you do not, AtlasGeo will ask you before continuing.

## Prepare the Environment

Requirements: Python 3.12+ and [uv](https://docs.astral.sh/uv/).

```bash
git clone https://github.com/AtlasGeo-AI/AtlasGeo-AI && cd AtlasGeo-AI
uv sync --extra dev                    # add --extra lidar --extra geo --extra remote_sensing as needed
atlasgeo init --default                # creates ~/.atlasgeo (does not touch the repo)
atlasgeo doctor                        # shows what is missing on your computer

uv run pytest -q -p no:cacheprovider   # full suite (~3 min); one module: uv run pytest atlasgeo_ai/gateway -q
uv run ruff check atlasgeo_ai          # lint
```

Tests do not require QGIS, ArcGIS, or ENVI: they use test doubles. CI runs the suite on Windows.

## How to Contribute

1. Open an issue (or comment on an existing one) to agree on the change, especially if it is large.
2. Create a branch from `master`: `feat/<topic>`, `fix/<topic>`, or `docs/<topic>`.
3. Make small commits with messages such as `feat(gateway): …`, `fix(rustgis): …`, `docs: …`, `test: …`, or `chore: …`.
4. Before opening a pull request, make sure `uv run pytest -q` and `uv run ruff check atlasgeo_ai` pass.
5. In the pull request, explain **what** changed and **why**, and how you tested it (which system and software).

## Project Rules

- **Do not break Windows.** It is the tested platform. Changes for another system belong in dedicated branches and must not change Windows behavior.
- **MCP tools:** every new tool must have a strict JSON Schema. Coordinates use `[longitude, latitude]`.
- **GIS:** validate geometries (`is_valid`) before heavy operations and project to UTM to measure distances or areas.
- **Generated scripts:** include the contract header (`SCRIPT_ID`, `DESCRIPTION`, `INPUTS`, `OUTPUTS`, `DEPENDENCIES`, `EPSG_TARGET`) and clean up temporary files.
- **Brain:** learned information (lessons, errors, jobs, scripts) always goes to LEARNING. Only skills and documents go to BASE, using `atlasgeo skill sync-brain` or `atlasgeo ingest --base`. Do not upload nodes containing personal data, paths from your computer, or project names.
- **User data stays outside the repo:** generated scripts, logs, and notes live in `~/.atlasgeo`. Do not commit them.
- **Privacy:** before uploading screenshots, logs, or examples, remove paths containing your username, keys, and third-party data.

## Adding Things

<details>
<summary><b>A tool for an existing backend</b></summary>

1. Add it to the backend's `server.py` (`atlasgeo_ai/builtin_mcps/<backend>/`) as an `async` function with its schema.
2. If it calls anything blocking (disk, subprocesses, network), run it with `asyncio.to_thread`.
3. Add tests to the backend's `tests/` folder.
4. If it covers a new task, register it so `atlasgeo capabilities` can find it.
</details>

<details>
<summary><b>A skill</b></summary>

1. Create the file in `atlasgeo_ai/builtin_skills/<area>/` with a YAML header (`name`, `description`, `version`, `actualizado`, `revisar_antes`, `confianza`, `areas`) and the required sections.
2. Describe the **method**, not a specific program; cite at least three sources (including one authoritative source) and mark figures without a source as `(practical rule of thumb)`.
3. `atlasgeo skill validate` must pass without errors. If you are a maintainer, run `atlasgeo skill sync-brain`.
</details>

<details>
<summary><b>Linux or macOS support</b></summary>

This is the most useful contribution right now. Start by running the suite on your system, choose a failure, and fix it without changing Windows behavior. System differences are concentrated in a few helper functions rather than spread throughout the code. State the system and version you used in the pull request.
</details>

<details>
<summary><b>A new LLM client</b></summary>

Declare it in `atlasgeo_ai/tools/clients.py` (`CLIENTS`): name, binaries to look for, configuration paths, and format (JSON, TOML, or YAML). Add a test with a simulated `HOME`.
</details>

## What to Include When Reporting a Bug

Operating system and Python version, output from `atlasgeo doctor`, the command or task that failed, and the relevant excerpt from `~/.atlasgeo/logs/gateway.log` (with private paths and keys removed).

## License

By contributing, you agree that your contribution will be published under the project's [Apache 2.0 license](LICENSE).
