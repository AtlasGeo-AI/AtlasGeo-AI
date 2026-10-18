# ==============================================================================
# SCRIPT_ID: atlasgeo_main_shim
# DESCRIPTION: Shim de compatibilidad. El gateway real vive en atlasgeo_ai/main.py;
#   este archivo solo reenvia para no romper clientes MCP que apuntaban a la raiz.
# ==============================================================================

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from atlasgeo_ai.main import main  # noqa: E402

if __name__ == "__main__":
    main()
