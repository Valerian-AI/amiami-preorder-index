"""Starts the app and opens it in the browser.

This is the entry point of the packaged Windows program (FigurePreOrderIndexer.exe) and also
works from source:  python launcher.py
"""

from __future__ import annotations

import argparse
import json
import multiprocessing
import socket
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser

from config import APP_NAME, APP_VERSION, DATA_DIR, HOST, KOFI_URL, PORT

HEALTH_ID = "figure-preorder-indexer"


def _port_is_free(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.5)
        return sock.connect_ex((host, port)) != 0


def is_our_app(host: str, port: int) -> bool:
    try:
        with urllib.request.urlopen(f"http://{host}:{port}/api/health", timeout=1.5) as resp:
            return json.load(resp).get("app") == HEALTH_ID
    except (OSError, ValueError, urllib.error.URLError):
        return False


def choose_port(host: str, preferred: int, tries: int = 20) -> tuple[int, bool]:
    """Return (port, already_running). If our app already listens on `preferred`, reuse it."""
    for port in range(preferred, preferred + tries):
        if _port_is_free(host, port):
            return port, False
        if is_our_app(host, port):
            return port, True
    raise RuntimeError(f"No free port found between {preferred} and {preferred + tries - 1}.")


def open_when_ready(host: str, port: int, timeout: float = 30.0) -> None:
    deadline = time.time() + timeout
    while time.time() < deadline:
        if is_our_app(host, port):
            webbrowser.open(f"http://{host}:{port}/")
            return
        time.sleep(0.3)


def _safe_console() -> None:
    """Windows consoles can be cp1252; never crash on a character they can't show."""
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(errors="replace")
        except (AttributeError, ValueError):
            pass


def banner(url: str) -> str:
    return "\n".join(
        [
            "",
            f"  {APP_NAME}  v{APP_VERSION}",
            f"  Running at {url}",
            f"  Your data is stored in: {DATA_DIR}",
            "",
            "  Keep this window open while you use the app. Close it to quit.",
            f"  Free and ad-free. Tips are welcome: {KOFI_URL}",
            "",
        ]
    )


def self_test() -> int:
    """Check that everything the program needs is present and starts. Used by the build."""
    import asyncio
    import warnings

    from config import APP_DIR

    warnings.filterwarnings("ignore", message=".*starlette.testclient.*")  # library notice, not a problem
    problems: list[str] = []

    def check(label: str, ok: bool, detail: str = "") -> None:
        print(f"  [{'ok' if ok else 'FAIL'}] {label}{(' - ' + detail) if detail and not ok else ''}")
        if not ok:
            problems.append(label)

    print(f"{APP_NAME} {APP_VERSION} self-test")
    for rel in ("templates/index.html", "static/css/app.css", "static/js/app.js", "static/js/alpine.min.js",
                "static/i18n/en.json", "static/i18n/es.json", "static/img/favicon.svg", "LICENSE"):
        check(f"file {rel}", (APP_DIR / rel).is_file())

    try:
        from fastapi.testclient import TestClient

        import database
        from main import app

        database.init_db()
        client = TestClient(app)
        for path in ("/", "/api/state", "/api/health", "/static/css/app.css"):
            check(f"GET {path}", client.get(path).status_code == 200)
    except Exception as exc:
        check("app starts", False, f"{type(exc).__name__}: {exc}")

    async def driver_starts() -> str:
        from playwright.async_api import async_playwright

        async with async_playwright() as p:
            return p.chromium.name

    try:
        check("browser driver starts", asyncio.run(driver_starts()) == "chromium")
    except Exception as exc:
        check("browser driver starts", False, f"{type(exc).__name__}: {exc}")

    print("Self-test passed." if not problems else f"Self-test FAILED: {', '.join(problems)}")
    return 1 if problems else 0


def check_browser() -> int:
    """Open the browser the app would use, load a tiny page and close it. For troubleshooting."""
    import asyncio

    async def run() -> str:
        from playwright.async_api import async_playwright

        from vendors.base import browser_channels, launch_context

        print("Browsers tried, in order:", ", ".join(c or "bundled chromium" for c in browser_channels()))
        async with async_playwright() as p:
            context = await launch_context(p, headless=True)
            try:
                page = context.pages[0] if context.pages else await context.new_page()
                await page.goto("data:text/html,<title>fpi-ok</title>")
                return await page.title()
            finally:
                await context.close()

    try:
        title = asyncio.run(run())
    except Exception as exc:
        print(f"FAILED: {type(exc).__name__}: {exc}")
        print("Install Microsoft Edge or Google Chrome, or see FPI_BROWSER / FPI_BROWSER_PATH in .env.example.")
        return 1
    if title != "fpi-ok":
        print(f"FAILED: unexpected page title {title!r}")
        return 1
    print("Browser OK: the program can open and control a browser.")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="FigurePreOrderIndexer", description=APP_NAME)
    parser.add_argument("--host", default=HOST, help="address to listen on (default: %(default)s)")
    parser.add_argument("--port", type=int, default=PORT, help="port to listen on (default: %(default)s)")
    parser.add_argument("--no-browser", action="store_true", help="do not open the browser automatically")
    parser.add_argument("--version", action="store_true", help="print the version and exit")
    parser.add_argument("--self-test", action="store_true", help="check the installation and exit")
    parser.add_argument("--check-browser", action="store_true", help="check that a browser can be opened and exit")
    args = parser.parse_args(argv)

    _safe_console()
    if args.version:
        print(f"{APP_NAME} {APP_VERSION}")
        return 0

    if args.self_test:
        return self_test()
    if args.check_browser:
        return check_browser()

    try:
        port, running = choose_port(args.host, args.port)
    except RuntimeError as exc:
        print(f"ERROR: {exc}")
        return 1
    url = f"http://{args.host}:{port}/"
    if running:
        print(f"{APP_NAME} is already running. Opening it in your browser: {url}")
        if not args.no_browser:
            webbrowser.open(url)
        return 0

    print(banner(url))
    if not args.no_browser:
        threading.Thread(target=open_when_ready, args=(args.host, port), daemon=True).start()

    import uvicorn

    from main import app  # imported late so --version and port checks stay instant

    try:
        uvicorn.run(app, host=args.host, port=port, log_level="warning")
    except KeyboardInterrupt:
        pass
    return 0


if __name__ == "__main__":
    multiprocessing.freeze_support()
    raise SystemExit(main())
