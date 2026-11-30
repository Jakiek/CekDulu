"""Route HTTP. Objek `templates` dipakai bersama oleh route dan middleware."""

from pathlib import Path

from fastapi import Request
from fastapi.templating import Jinja2Templates

DIR_APP = Path(__file__).resolve().parent.parent
templates = Jinja2Templates(directory=DIR_APP / "templates")


def adalah_htmx(request: Request) -> bool:
    """True jika request dikirim HTMX (balasan berupa partial)."""
    return request.headers.get("HX-Request") == "true"
