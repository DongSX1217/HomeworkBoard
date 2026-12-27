"""File centre: browser, preview, raw inline content and download (login only)."""
from __future__ import annotations

import mimetypes
from pathlib import Path

from flask import Blueprint, abort, jsonify, render_template, request, send_file

from ..security import login_required
from ..services import get_services
from ..services.files import InvalidPath

bp = Blueprint("files", __name__)


@bp.get("/file")
@login_required
def browser():
    service = get_services().files
    path = request.args.get("path", "")
    try:
        context = service.browser_context(path)
    except (InvalidPath, FileNotFoundError, OSError):
        abort(404)
    return render_template("file/index.html", **context)


@bp.get("/api/files")
@login_required
def api_list():
    service = get_services().files
    path = request.args.get("path", "")
    try:
        return jsonify(service.api_list(path))
    except (InvalidPath, FileNotFoundError, OSError):
        return jsonify({"error": "路径不存在或不允许访问"}), 404


@bp.get("/files/view/<path:relpath>")
@login_required
def preview(relpath: str):
    service = get_services().files
    try:
        context = service.preview_context(relpath)
    except (InvalidPath, FileNotFoundError, OSError):
        abort(404)
    return render_template("file/preview.html", **context)


@bp.get("/files/raw/<path:relpath>")
@login_required
def raw(relpath: str):
    service = get_services().files
    try:
        target, name, ext = service.file_for_response(relpath)
    except (InvalidPath, FileNotFoundError, OSError):
        abort(404)
    mimetype = mimetypes.guess_type(name)[0] or "application/octet-stream"
    response = send_file(
        target,
        mimetype=mimetype,
        as_attachment=False,
        download_name=name,
        max_age=0,
        conditional=True,
    )
    for header, value in service.inline_security_headers(ext).items():
        response.headers[header] = value
    return response


@bp.get("/files/download/<path:relpath>")
@login_required
def download(relpath: str):
    service = get_services().files
    try:
        target, name, _ext = service.file_for_response(relpath)
    except (InvalidPath, FileNotFoundError, OSError):
        abort(404)
    response = send_file(
        target,
        as_attachment=True,
        download_name=name,
        max_age=0,
        conditional=True,
    )
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Cache-Control"] = "private, no-store"
    return response
