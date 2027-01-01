from __future__ import annotations

import os
import platform
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _build_deb(binary_path: Path, arch: str) -> None:
    dpkg_deb = shutil.which("dpkg-deb")
    if not dpkg_deb:
        return

    deb_arch = {"x86_64": "amd64", "amd64": "amd64", "aarch64": "arm64", "arm64": "arm64"}.get(
        arch, arch
    )
    pkg_root = ROOT / "build" / "deb"
    if pkg_root.exists():
        shutil.rmtree(pkg_root)

    (pkg_root / "DEBIAN").mkdir(parents=True)
    (pkg_root / "usr" / "bin").mkdir(parents=True)
    (pkg_root / "usr" / "share" / "applications").mkdir(parents=True)
    (pkg_root / "usr" / "share" / "icons" / "hicolor" / "256x256" / "apps").mkdir(parents=True)

    target_bin = pkg_root / "usr" / "bin" / "scholarai"
    shutil.copy2(binary_path, target_bin)
    target_bin.chmod(0o755)

    icon_src = ROOT / "frontend" / "dist" / "icon-name.png"
    if icon_src.exists():
        shutil.copy2(
            icon_src,
            pkg_root / "usr" / "share" / "icons" / "hicolor" / "256x256" / "apps" / "scholarai.png",
        )

    (pkg_root / "usr" / "share" / "applications" / "scholarai.desktop").write_text(
        "\n".join(
            [
                "[Desktop Entry]",
                "Version=1.0",
                "Type=Application",
                "Name=ScholarAI",
                "Comment=Local-first AI Study Assistant",
                "Exec=/usr/bin/scholarai",
                "Icon=scholarai",
                "Terminal=false",
                "StartupNotify=true",
                "Categories=Education;Utility;",
                "",
            ]
        ),
        encoding="utf-8",
    )

    (pkg_root / "DEBIAN" / "control").write_text(
        "\n".join(
            [
                "Package: scholarai",
                "Version: 0.1.0",
                "Section: education",
                "Priority: optional",
                f"Architecture: {deb_arch}",
                "Maintainer: ScholarAI",
                "Description: Local-first AI Study Assistant",
                "",
            ]
        ),
        encoding="utf-8",
    )

    deb_out = ROOT / "dist" / f"ScholarAI-linux-{arch}.deb"
    subprocess.run([dpkg_deb, "--build", "--root-owner-group", str(pkg_root), str(deb_out)], check=True)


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

    built_bin = ROOT / "dist" / out_name
    if os_name == "linux" and built_bin.exists():
        _build_deb(built_bin, arch)


if __name__ == "__main__":
    main()
