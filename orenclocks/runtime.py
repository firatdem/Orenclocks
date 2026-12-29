"""Container entry point. CLI migrations, restore checks and tests never start a timer."""

import sys
import time
from threading import Thread

from orenclocks import create_app, db
from orenclocks.services.auto_close import process_due


def _timer(app):
    # Gunicorn loads the factory in each worker. PostgreSQL locks divide due
    # shifts safely. No leader election or in-memory queue needs to survive a restart.
    with app.app_context():
        ready = False
        while True:
            try:
                ready = ready or db.ready()
                delay = process_due() if ready else 60
            except Exception:  # noqa: BLE001 - a failed batch must not terminate the worker's timer
                # Never log a connection string, SQL parameters or staff details.
                print('{"event":"auto_close_failed","retry_seconds":30}', file=sys.stderr, flush=True)
                ready = False
                delay = 30
            time.sleep(delay)


def serve():
    app = create_app()
    Thread(target=_timer, args=(app,), name="auto-close", daemon=True).start()
    return app
