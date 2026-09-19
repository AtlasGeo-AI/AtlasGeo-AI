# ==============================================================================
# SCRIPT_ID: arcgis_addin_build
# DESCRIPTION: Compila el add-in de ArcGIS Pro (AtlasBridge) con `dotnet build` y lo empaqueta como
#   .esriAddinX (zip: Config.daml + Images/ + Install/<dll>), una variante por .NET de Pro:
#   net6.0-windows (Pro 3.0-3.4) y net8.0-windows (Pro 3.5+). Solo lo necesita quien compila; los
#   usuarios reciben los .esriAddinX ya hechos en dist/.
# INPUTS: {"argv": "[--only net6|net8]"}
# OUTPUTS: {"files": "dist/AtlasBridge_net6.esriAddinX, dist/AtlasBridge_net8.esriAddinX"}
# DEPENDENCIES: [dotnet SDK 8+, ArcGIS Pro instalado (referencias)]
# EPSG_TARGET: n/a
# ==============================================================================

from __future__ import annotations

import shutil
import struct
import subprocess
import sys
import zlib
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
VARIANTS = {"net6": "net6.0-windows", "net8": "net8.0-windows"}


def _dotnet() -> str:
    found = shutil.which("dotnet") or r"C:\Program Files\dotnet\dotnet.exe"
    if not Path(found).exists():
        raise SystemExit("Falta el .NET SDK (winget install Microsoft.DotNet.SDK.8).")
    return found


def _icon(path: Path) -> None:
    """PNG 32x32 minimo (cuadro verde) para AddInInfo; sin dependencias."""
    w = h = 32
    raw = b"".join(b"\x00" + bytes([75, 226, 119, 255]) * w for _ in range(h))

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body) & 0xFFFFFFFF)

    png = (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 6, 0, 0, 0))
           + chunk(b"IDAT", zlib.compress(raw)) + chunk(b"IEND", b""))
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(png)


def build(variant: str) -> Path:
    tfm = VARIANTS[variant]
    out = HERE / "obj_out" / variant
    if out.exists():
        shutil.rmtree(out)
    subprocess.run([_dotnet(), "build", str(HERE / "AtlasBridge.csproj"), "-c", "Release",
                    f"-p:TargetFramework={tfm}", "-o", str(out), "--nologo", "-v", "minimal"], check=True, cwd=HERE)
    icon = HERE / "Images" / "AddinDesktop32.png"
    if not icon.exists():
        _icon(icon)
    dist = HERE / "dist"
    dist.mkdir(exist_ok=True)
    target = dist / f"AtlasBridge_{variant}.esriAddinX"
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(HERE / "Config.daml", "Config.daml")
        z.write(icon, "Images/AddinDesktop32.png")
        z.write(out / "AtlasBridge.dll", "Install/AtlasBridge.dll")
    return target


if __name__ == "__main__":
    wanted = sys.argv[sys.argv.index("--only") + 1:][:1] if "--only" in sys.argv else list(VARIANTS)
    for v in wanted:
        print("->", build(v))
