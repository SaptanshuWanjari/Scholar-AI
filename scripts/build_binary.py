from __future__ import annotations

import os
import platform
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def main() -> None:
    sep = os.pathsep
    os_name = platform.system().lower()
    arch = platform.machine().lower()
    suffix = ".exe" if os_name == "windows" else ""
    out_name = f"ScholarAI-{os_name}-{arch}{suffix}"

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--name",
        out_name.removesuffix(".exe"),
        "--distpath",
        str(ROOT / "dist"),
        "--workpath",
        str(ROOT / "build" / "pyinstaller"),
        "--specpath",
        str(ROOT / "build"),
        "--add-data",
        f"{ROOT / 'frontend' / 'dist'}{sep}frontend/dist",
        "--add-data",
        f"{ROOT / 'config'}{sep}config",
        "--collect-all",
        "scholar_rust",
        "--collect-all",
        "lancedb",
        "--collect-all",
        "pyarrow",
        "--collect-all",
        "pymupdf",
        "--collect-all",
        "pymupdf_layout",
        "--collect-all",
        "uvicorn",
        "--collect-all",
        "fastapi",
        "--hidden-import",
        "scholarai.api.app",
        str(ROOT / "scholarai" / "launcher.py"),
    ]
    subprocess.run(cmd, check=True, cwd=str(ROOT))


if __name__ == "__main__":
    main()
