"""Start the local server and show it in a desktop window."""
import argparse
import secrets
import socket
import threading
import time
import webbrowser

import uvicorn

from .server import create_app


def main():
    args = argparse.ArgumentParser(description="SLM Workbench")
    args.add_argument("--browser", action="store_true", help="open in your browser instead of a window")
    args.add_argument("--port", type=int, default=0, help="port to use (default: any free one)")
    opts = args.parse_args()

    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    sock.bind(("127.0.0.1", opts.port))
    port, key = sock.getsockname()[1], secrets.token_urlsafe(32)
    server = uvicorn.Server(uvicorn.Config(create_app(key, port), log_level="warning", access_log=False))
    thread = threading.Thread(target=server.run, kwargs={"sockets": [sock]}, daemon=True)
    thread.start()
    while not server.started:
        if not thread.is_alive():
            raise SystemExit("The local server could not start.")
        time.sleep(0.05)
    url = f"http://127.0.0.1:{port}/?key={key}"

    if not opts.browser:
        try:
            import webview
            webview.create_window("SLM Workbench", url, width=1240, height=820, min_size=(900, 600))
            webview.start()
            server.should_exit = True
            thread.join(5)
            return
        except Exception as e:  # no display or no web view on this system
            print(f"No desktop window available ({e}). Opening your browser instead.")
    print(f"SLM Workbench is running. Open this address, and press Ctrl+C to stop:\n{url}")
    webbrowser.open(url)
    try:
        while thread.is_alive():
            thread.join(0.5)
    except KeyboardInterrupt:
        server.should_exit = True
        thread.join(5)
