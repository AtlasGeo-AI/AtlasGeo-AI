# ==============================================================================
# SCRIPT_ID: atlas_ai_entry
# DESCRIPTION: Entry point del CLI de AtlasAI (Fases 4 y 5). Delega en cli.cli.
# INPUTS: {"argv": "subcomandos (detect|install|setup|add-*|rm-*|list|use|ui)"}
# OUTPUTS: {"stdout": "reportes"}
# DEPENDENCIES: [cli.cli]
# EPSG_TARGET: dynamic
# ==============================================================================

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from atlas_ai.cli.cli import main  # noqa: E402

if __name__ == "__main__":
    main()
