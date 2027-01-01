from __future__ import annotations

import sys
from pathlib import Path

from scholarai.desktop_register import register_desktop_app, unregister_desktop_app


def test_register_and_unregister_linux(tmp_path: Path, monkeypatch) -> None:
    fake_home = tmp_path / "home"
    fake_home.mkdir()
    fake_exe = tmp_path / "ScholarAI-linux-x86_64"
    fake_exe.write_bytes(b"#!/bin/sh\necho ok\n")
    fake_exe.chmod(0o755)

    bundle = tmp_path / "bundle"
    (bundle / "frontend" / "dist").mkdir(parents=True)
    (bundle / "frontend" / "dist" / "icon-name.png").write_bytes(b"png")

    monkeypatch.setattr(sys, "platform", "linux")
    monkeypatch.setattr(sys, "executable", str(fake_exe))
    monkeypatch.setattr(sys, "_MEIPASS", str(bundle), raising=False)
    monkeypatch.setattr(Path, "home", classmethod(lambda cls: fake_home))

    desktop_path = register_desktop_app(force=True)
    assert desktop_path is not None
    assert desktop_path.exists()
    content = desktop_path.read_text(encoding="utf-8")
    assert "Name=ScholarAI" in content
    assert f"Exec={fake_home / '.local' / 'bin' / 'scholarai'}" in content
    assert (fake_home / ".local" / "bin" / "scholarai").exists()
    assert (fake_home / ".local" / "share" / "icons" / "hicolor" / "256x256" / "apps" / "scholarai.png").exists()

    unregister_desktop_app()
    assert not desktop_path.exists()
    assert not (fake_home / ".local" / "bin" / "scholarai").exists()
