"""HomeworkBoard entry point.

Keep this file tiny: configuration, security and routes live in the
``homeworkboard`` package.  ``python app.py`` starts the development server;
WSGI servers can import ``app`` from here (or call ``homeworkboard.create_app``).
"""
from __future__ import annotations

import os

from homeworkboard import create_app

app = create_app()
application = app


if __name__ == "__main__":
    app.run(
        host=os.environ.get("HOST", "0.0.0.0"),
        port=int(os.environ.get("PORT", "2026")),
        debug=True,#bool(app.config.get("DEBUG", False)),
        threaded=True,
    )
