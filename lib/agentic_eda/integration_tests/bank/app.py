"""The app hosting the Transfer desk: `uvicorn bank.app:app`."""

from agentic_eda import console
from starlette.applications import Starlette

from .desk import attach

console.configure_logging()

app = Starlette()
attach(app)
