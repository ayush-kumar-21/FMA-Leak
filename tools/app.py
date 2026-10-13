#!/usr/bin/env python3
"""Native desktop window for the project graph.

    uv run --with pywebview tools/app.py      # or: make app

Same page and runner as tools/graph.py, hosted in the OS's own web view (WKWebView on macOS, WebView2 on
Windows, GTK/Qt WebKit on Linux). Where no native web view can start (pywebview not installable for this Python,
no WebView2 runtime, no GTK/Qt), it says why and opens the default browser instead, so the UI still works.
"""
import threading
import webbrowser
from http.server import ThreadingHTTPServer

import graph

# Fixed port so the page's saved panel state (localStorage is per-origin) survives
# relaunches; fall back to any free port if something else holds it.
try:
    server = ThreadingHTTPServer(("127.0.0.1", 8778), graph.H)
except OSError:
    server = ThreadingHTTPServer(("127.0.0.1", 0), graph.H)
threading.Thread(target=server.serve_forever, daemon=True).start()
url = "http://127.0.0.1:%d" % server.server_port

try:
    import webview
    webview.create_window("FMA-Leak", url, width=1400, height=860)
    webview.start()
except Exception as e:                      # ImportError, or a platform without a usable web view
    print("No native window available (%s: %s); opening %s in your browser. Press Ctrl+C to stop."
          % (type(e).__name__, e, url))
    webbrowser.open(url)
    try:
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
