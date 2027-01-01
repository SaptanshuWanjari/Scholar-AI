from __future__ import annotations

import multiprocessing
import os
import sys
import threading
import time
import urllib.request
import webbrowser

import uvicorn

from scholarai.api.app import app
from scholarai.desktop_register import register_desktop_app, unregister_desktop_app


def _open_browser_when_ready(url: str) -> None:
    if os.environ.get("SCHOLARAI_NO_BROWSER") == "1":
        return
    for _ in range(30):
        try:
            with urllib.request.urlopen(f"{url}/api/health", timeout=0.5) as resp:
                if resp.status == 200:
                    webbrowser.open(url)
                    return
        except Exception:
            time.sleep(0.25)


def main() -> None:
    multiprocessing.freeze_support()
    if "--uninstall" in sys.argv:
        unregister_desktop_app()
        return
    if "--register-only" in sys.argv:
        register_desktop_app(force=True)
        return
    if getattr(sys, "frozen", False):
        register_desktop_app()

    host = os.environ.get("SCHOLARAI_HOST", "127.0.0.1")
    port = int(os.environ.get("SCHOLARAI_PORT", "8000"))
    url = f"http://{host}:{port}"
    threading.Thread(target=_open_browser_when_ready, args=(url,), daemon=True).start()
    uvicorn.run(app, host=host, port=port, log_level="info")


if __name__ == "__main__":
    main()
