"""HomeworkBoard entry point.

Keep this file tiny: configuration, security and routes live in the
``homeworkboard`` package.  ``python app.py`` starts the development server on
ports 2026 and 2027 by default (override with ``PORT`` / ``PORTS``);
WSGI servers can import ``app`` from here (or call ``homeworkboard.create_app``).
"""
from __future__ import annotations

import os
import sys
import threading

from werkzeug.debug import DebuggedApplication
from werkzeug.serving import make_server

from homeworkboard import create_app
from homeworkboard.config import parse_ports

app = create_app()
application = app

DEFAULT_PORTS = (2026, 2027)


def configured_ports() -> list[int]:
    raw = os.environ.get("PORTS") or os.environ.get("PORT")
    ports = parse_ports(raw) if raw else []
    return ports or list(DEFAULT_PORTS)


def serve() -> None:
    host = os.environ.get("HOST", "0.0.0.0")
    debug = bool(app.config.get("DEBUG", False))
    ports = configured_ports()
    servers = []
    for port in ports:
        target = DebuggedApplication(app, evalex=True) if debug else app
        try:
            server = make_server(host, port, target, threaded=True)
        except OSError as exc:
            print(f"[HomeworkBoard] 无法监听 {host}:{port}：{exc}", file=sys.stderr, flush=True)
            continue
        servers.append((port, server))
    if not servers:
        raise SystemExit("没有可用的监听端口。")
    for port, _server in servers:
        print(f"[HomeworkBoard] 监听 http://{host}:{port}/", flush=True)
    for port, server in servers[1:]:
        threading.Thread(
            target=server.serve_forever, name=f"hb-http-{port}", daemon=True
        ).start()
    try:
        servers[0][1].serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        for _port, server in servers:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    serve()
