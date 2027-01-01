from __future__ import annotations

import os
import plistlib
import shutil
import subprocess
import sys
from pathlib import Path


def _bundled_icon() -> Path | None:
    base = Path(getattr(sys, "_MEIPASS", Path(__file__).resolve().parent.parent))
    for candidate in (
        base / "frontend" / "dist" / "icon-name.png",
        base / "frontend" / "public" / "icon-name.png",
    ):
        if candidate.exists():
            return candidate
    return None


def _register_linux(exe_path: Path, home: Path) -> Path:
    bin_dir = home / ".local" / "bin"
    apps_dir = home / ".local" / "share" / "applications"
    icons_dir = home / ".local" / "share" / "icons" / "hicolor" / "256x256" / "apps"
    bin_dir.mkdir(parents=True, exist_ok=True)
    apps_dir.mkdir(parents=True, exist_ok=True)
    icons_dir.mkdir(parents=True, exist_ok=True)

    target_bin = bin_dir / "scholarai"
    if exe_path.resolve() != target_bin.resolve():
        shutil.copy2(exe_path, target_bin)
        target_bin.chmod(0o755)

    icon_src = _bundled_icon()
    icon_value = "scholarai"
    if icon_src is not None:
        shutil.copy2(icon_src, icons_dir / "scholarai.png")

    desktop_file = apps_dir / "scholarai.desktop"
    desktop_file.write_text(
        "\n".join(
            [
                "[Desktop Entry]",
                "Version=1.0",
                "Type=Application",
                "Name=ScholarAI",
                "Comment=Local-first AI Study Assistant",
                f"Exec={target_bin}",
                f"Icon={icon_value}",
                "Terminal=false",
                "StartupNotify=true",
                "Categories=Education;Utility;",
                "",
            ]
        ),
        encoding="utf-8",
    )
    desktop_file.chmod(0o644)

    updater = shutil.which("update-desktop-database")
    if updater:
        subprocess.run([updater, str(apps_dir)], check=False, capture_output=True)
    return desktop_file


def _register_macos(exe_path: Path, home: Path) -> Path:
    app_dir = home / "Applications" / "ScholarAI.app"
    macos_dir = app_dir / "Contents" / "MacOS"
    res_dir = app_dir / "Contents" / "Resources"
    macos_dir.mkdir(parents=True, exist_ok=True)
    res_dir.mkdir(parents=True, exist_ok=True)

    target_bin = macos_dir / "ScholarAI"
    if exe_path.resolve() != target_bin.resolve():
        shutil.copy2(exe_path, target_bin)
        target_bin.chmod(0o755)

    icon_src = _bundled_icon()
    if icon_src is not None:
        shutil.copy2(icon_src, res_dir / "icon.png")

    plist_path = app_dir / "Contents" / "Info.plist"
    with plist_path.open("wb") as fh:
        plistlib.dump(
            {
                "CFBundleName": "ScholarAI",
                "CFBundleDisplayName": "ScholarAI",
                "CFBundleIdentifier": "io.github.saptanshuwanjari.scholarai",
                "CFBundleVersion": "0.1.0",
                "CFBundleExecutable": "ScholarAI",
                "CFBundlePackageType": "APPL",
            },
            fh,
        )
    return app_dir


def _register_windows(exe_path: Path) -> Path | None:
    appdata = os.environ.get("APPDATA")
    if not appdata:
        return None
    programs_dir = Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
    programs_dir.mkdir(parents=True, exist_ok=True)
    lnk_path = programs_dir / "ScholarAI.lnk"
    ps_script = (
        "$s=(New-Object -COM WScript.Shell).CreateShortcut("
        f"'{str(lnk_path)}');"
        f"$s.TargetPath='{str(exe_path)}';"
        f"$s.WorkingDirectory='{str(exe_path.parent)}';"
        "$s.Description='Local-first AI Study Assistant';"
        "$s.Save()"
    )
    subprocess.run(
        ["powershell", "-NoProfile", "-NonInteractive", "-Command", ps_script],
        check=False,
        capture_output=True,
    )
    return lnk_path


def register_desktop_app(force: bool = False) -> Path | None:
    if not force and os.environ.get("SCHOLARAI_NO_REGISTER") == "1":
        return None
    exe_path = Path(sys.executable).resolve()
    home = Path.home()
    try:
        if sys.platform.startswith("linux"):
            return _register_linux(exe_path, home)
        if sys.platform == "darwin":
            return _register_macos(exe_path, home)
        if sys.platform == "win32":
            return _register_windows(exe_path)
    except Exception:
        return None
    return None


def unregister_desktop_app() -> None:
    home = Path.home()
    if sys.platform.startswith("linux"):
        for p in (
            home / ".local" / "share" / "applications" / "scholarai.desktop",
            home / ".local" / "share" / "icons" / "hicolor" / "256x256" / "apps" / "scholarai.png",
            home / ".local" / "bin" / "scholarai",
        ):
            p.unlink(missing_ok=True)
    elif sys.platform == "darwin":
        shutil.rmtree(home / "Applications" / "ScholarAI.app", ignore_errors=True)
    elif sys.platform == "win32":
        appdata = os.environ.get("APPDATA")
        if appdata:
            lnk = Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "ScholarAI.lnk"
            lnk.unlink(missing_ok=True)
