from flask import Blueprint

from orenclocks.http.auth import require
from orenclocks.services import board

bp = Blueprint("board", __name__)


@bp.get("/api/board")
@require("admin", "manager")
def crew_board(actor):
    return board.snapshot(actor)
