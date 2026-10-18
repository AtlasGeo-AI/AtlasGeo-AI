# ==============================================================================
# SCRIPT_ID: atlasgeo_ai_entry
# DESCRIPTION: Entry point del CLI de AtlasGeo AI (Fases 4 y 5). Delega en
#   views.cli.main.
# INPUTS: {"argv": "subcomandos (detect|install|setup|add-*|rm-*|list|use|ui)"}
# OUTPUTS: {"stdout": "reportes"}
# DEPENDENCIES: [views.cli.main]
# EPSG_TARGET: dynamic
# ==============================================================================

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from atlasgeo_ai.views.cli.main import main  # noqa: E402

if __name__ == "__main__":
    main()
