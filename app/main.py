"""HTTP service for the final test: the six calls of INTERFACE.md.

For the planner (the final test uses none of these): GET / is the planner UI (app/web), GET /ui/state a
read-only view of the session for it (app/ui.py), GET /ui/samples and /ui/sample/<name> the example
documents, GET /ui/file/<run>/<name> an attachment sent earlier, POST /ui/discard drops an open proposal.

Run locally: python -m app.main
"""

import logging
import mimetypes
import threading
from pathlib import Path

import fastapi
import pydantic
import uvicorn
from fastapi import responses

from app import agent, config, ui

LOGGER = logging.getLogger(__name__)
WEB = Path(__file__).resolve().parent / "web"
SAMPLES = Path(__file__).resolve().parents[1] / "examples" / "documents"
# Shown in the browser, not downloaded.
TEXT_TYPES = {".eml": "text/plain; charset=utf-8", ".txt": "text/plain; charset=utf-8", ".csv": "text/csv; charset=utf-8",
              ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".html": "text/html; charset=utf-8",
              ".woff2": "font/woff2", ".pdf": "application/pdf", ".svg": "image/svg+xml"}


def _quietly(action, *arguments) -> None:
    """Run a step of the planner UI's record; it must never break a call of the final test."""
    try:
        action(*arguments)
    except Exception:  # noqa: BLE001
        LOGGER.exception("The planner UI record failed")


def _file(folder: Path, name: str) -> responses.Response:
    """A file inside folder, never outside it."""
    path = (folder / name).resolve()
    if folder.resolve() not in path.parents or not path.is_file():
        raise fastapi.HTTPException(404, "unknown path")
    media = TEXT_TYPES.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return responses.FileResponse(path, media_type=media, headers={"Cache-Control": "no-cache"},
                                  content_disposition_type="inline")


class FileIn(pydantic.BaseModel):
    name: str = ""
    content_base64: str = ""


class MessageIn(pydantic.BaseModel):
    text: str = ""
    files: list[FileIn] = pydantic.Field(default_factory=list)


class ProposeIn(pydantic.BaseModel):
    weeks: list[int] | None = pydantic.Field(None, description="Plan weeks of a break, when the planner settles them.")


def create_app(settings: config.Settings | None = None, start: bool = True) -> fastapi.FastAPI:
    """Build the app; with ``start`` the basic plan is solved in the background."""
    settings = settings or config.load()
    state = agent.Agent(settings)
    app = fastapi.FastAPI(title="Agnes")
    app.state.agent = state
    session = ui.Session(state)
    app.state.session = session
    if start:
        threading.Thread(target=state.start, name="basic-plan", daemon=True).start()

    def ready() -> None:
        if not state.ready.wait(timeout=280):
            raise fastapi.HTTPException(503, "The basic plan is not ready yet.")

    @app.get("/health")
    def health() -> responses.JSONResponse:
        if not state.ready.is_set():
            return responses.JSONResponse({"status": "starting"}, status_code=503)
        return responses.JSONResponse({"status": "ok"})

    @app.post("/reset")
    def reset() -> dict:
        ready()
        with state.lock:
            state.reset()
            _quietly(session.clear)
        return {"status": "ok"}

    @app.post("/message")
    def message(body: MessageIn) -> dict:
        ready()
        with state.lock:
            files = [file.model_dump() for file in body.files]
            _quietly(session.begin, body.text, files)
            try:
                reply = state.message(body.text, files)
            except Exception:  # noqa: BLE001 - the interface must always answer with a valid reply.
                LOGGER.exception("Message failed")
                state.pending = None
                reply = {"type": "decline", "text": "An internal error stopped me from handling this rule. No rule was changed."}
            finally:
                state.trace = None
            _quietly(session.finish, reply)
            return reply

    @app.post("/approve")
    def approve() -> dict:
        ready()
        with state.lock:
            had_pending = state.pending is not None
            result = state.approve()
            _quietly(session.approved_change, had_pending)
            return result

    @app.get("/plan")
    def plan() -> dict:
        ready()
        with state.lock:
            return state.plan()

    @app.get("/rules")
    def rules() -> dict:
        with state.lock:
            return state.rules()

    # Bonus track A: rules found in the planner log. Not part of the six interface calls; a
    # finding becomes active only through POST /approve.

    @app.get("/discoveries")
    def discoveries() -> dict:
        with state.lock:
            return state.discoveries()

    @app.post("/discoveries/{finding_id}/propose")
    def propose_discovery(finding_id: str, body: ProposeIn | None = None) -> dict:
        ready()
        with state.lock:
            weeks = body.weeks if body else None
            try:
                found = state._finding(finding_id)  # noqa: SLF001 - 404 before anything is recorded
            except KeyError as error:
                raise fastapi.HTTPException(404, f"No finding {finding_id}.") from error
            when = f" (weeks {', '.join(map(str, sorted(set(weeks))))})" if weeks else ""
            _quietly(session.begin, f"Propose the habit from the planner log: {found.title}{when}", [], "finding", finding_id)
            _quietly(session.step, "finding", "Took the habit from the planner log", "No model: the rule entry comes from the log")
            _quietly(lambda: session.note(**found.model_dump(mode="json", exclude={"rule"}), weeks=weeks,
                                          rule=found.rule.model_dump(mode="json", exclude_defaults=True)))
            try:
                reply = state.propose_finding(finding_id, weeks)
            except Exception:  # noqa: BLE001 - always answer with a valid reply.
                LOGGER.exception("Proposing a finding failed")
                state.pending = None
                reply = {"type": "decline", "text": "An internal error stopped me from proposing this finding. No rule was changed."}
            finally:
                state.trace = None
            _quietly(session.finish, reply)
            return reply

    @app.post("/discoveries/{finding_id}/reject")
    def reject_discovery(finding_id: str) -> dict:
        with state.lock:
            try:
                reply = state.reject_finding(finding_id)
            except KeyError as error:
                raise fastapi.HTTPException(404, f"No finding {finding_id}.") from error
            _quietly(session.rejected, reply, state._finding(finding_id).title)  # noqa: SLF001
            return reply

    # The planner UI. Read-only views, except /ui/discard, which drops an open proposal (the live plan stays).
    # None of them takes the agent's lock, so the page can follow a call while it runs.

    @app.get("/", include_in_schema=False)
    def page() -> responses.Response:
        return _file(WEB, "index.html")

    @app.get("/web/{name:path}", include_in_schema=False)
    def web(name: str) -> responses.Response:
        return _file(WEB, name)

    @app.get("/ui/state", include_in_schema=False)
    def ui_state() -> dict:
        return session.state()

    @app.get("/ui/samples", include_in_schema=False)
    def samples() -> dict:
        return {"samples": sorted(p.name for p in SAMPLES.glob("*") if p.is_file())}

    @app.get("/ui/sample/{name}", include_in_schema=False)
    def sample(name: str) -> responses.Response:
        return _file(SAMPLES, name)

    @app.get("/ui/file/{run}/{name}", include_in_schema=False)
    def attachment(run: int, name: str) -> responses.Response:
        content = session.files.get(f"{run}/{name}")
        if content is None:
            raise fastapi.HTTPException(404, "unknown file")
        media = TEXT_TYPES.get(Path(name).suffix.lower()) or mimetypes.guess_type(name)[0] or "application/octet-stream"
        return responses.Response(content, media_type=media, headers={"Content-Disposition": "inline"})

    @app.post("/ui/discard", include_in_schema=False)
    def discard() -> dict:
        with state.lock:
            if state.pending is not None:
                state.pending = None
                _quietly(session.discarded)
        return {"status": "ok"}

    return app


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = config.load()
    # The planner UI polls /ui/state; keep the access log readable.
    logging.getLogger("uvicorn.access").addFilter(
        lambda record: not any(f'"GET {path}' in record.getMessage() for path in ("/ui/state", "/web/"))
    )
    uvicorn.run(create_app(settings), host="0.0.0.0", port=settings.port, log_level="info")


if __name__ == "__main__":
    main()
