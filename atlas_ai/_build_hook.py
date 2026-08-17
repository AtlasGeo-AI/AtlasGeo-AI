"""Build hook de Hatch: incrusta el cerebro BASE en el wheel.

Copia el conocimiento de obsidian/AtlasAI (Memoria/, Docs/, Scripts/ y notas
raíz .md) a build_embed/AtlasAI, que force-include empaqueta como
atlas_ai/obsidian/AtlasAI. Excluye Logs/ (bitácora runtime). Además copia el
.obsidian/ del vault (config + plugins del cliente Obsidian) a
build_embed/.obsidian para que viaje con el paquete y `init` lo clone en el
cerebro de APRENDIZAJE. build_embed/ se limpia tras el build y está gitignored:
no contamina el repo ni el paquete fuente.
"""

from __future__ import annotations

import shutil
from pathlib import Path

from hatchling.builders.hooks.plugin.interface import BuildHookInterface

BRAIN_SRC = Path("obsidian") / "AtlasAI"
OBSIDIAN_CFG_SRC = Path("obsidian") / ".obsidian"
STAGING = Path("build_embed")
EXCLUDE_DIRS = {"Logs"}


class AtlasBrainHook(BuildHookInterface):
    def initialize(self, version: str, build_data: dict) -> None:
        root = Path(self.root)
        staging = root / STAGING
        brain_src = root / BRAIN_SRC
        cfg_src = root / OBSIDIAN_CFG_SRC

        if staging.exists():
            shutil.rmtree(staging)
        staging.mkdir(parents=True, exist_ok=True)

        if brain_src.is_dir():
            brain_stage = staging / "AtlasAI"
            brain_stage.mkdir(parents=True, exist_ok=True)
            for path in brain_src.rglob("*"):
                rel = path.relative_to(brain_src)
                if any(part in EXCLUDE_DIRS for part in rel.parts):
                    continue
                if path.is_file():
                    target = brain_stage / rel
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(path, target)

        # Config del cliente Obsidian (plugins incluidos) para clonarla en el
        # cerebro de APRENDIZAJE durante el init.
        if cfg_src.is_dir():
            cfg_stage = staging / ".obsidian"
            cfg_stage.mkdir(parents=True, exist_ok=True)
            for path in cfg_src.rglob("*"):
                if path.is_file():
                    target = cfg_stage / path.relative_to(cfg_src)
                    target.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(path, target)

    def finalize(self, version: str, build_data: dict, artifact_path: str) -> None:
        staging = Path(self.root) / STAGING
        if staging.exists():
            shutil.rmtree(staging)