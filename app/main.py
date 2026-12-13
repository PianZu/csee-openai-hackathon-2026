"""HTTP service for the final test: the six calls of INTERFACE.md.

For the planner (the final test uses none of these): GET / is the planner UI (app/web), GET /ui/state a
read-only view of the session for it (app/ui.py), GET /ui/samples and /ui/sample/<name> the example
documents, GET /ui/file/<run>/<name> an attachment sent earlier, POST /ui/approve and POST /ui/discard
approve or drop the open proposal only if it is still the one the page shows (else 409).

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
# Our own page assets (app/web), shown in the browser with their real type.
TEXT_TYPES = {".eml": "text/plain; charset=utf-8", ".txt": "text/plain; charset=utf-8", ".csv": "text/csv; charset=utf-8",
              ".js": "text/javascript; charset=utf-8", ".css": "text/css; charset=utf-8", ".html": "text/html; charset=utf-8",
              ".woff2": "font/woff2", ".pdf": "application/pdf", ".svg": "image/svg+xml"}
PLAIN_TEXT = "text/plain; charset=utf-8"
NOSNIFF = {"X-Content-Type-Options": "nosniff"}
STALE = "The proposal changed; reload."


def _quietly(action, *arguments) -> None:
    """Run a step of the planner UI's record; it must never break a call of the final test."""
    try:
        action(*arguments)
    except Exception:  # noqa: BLE001
        LOGGER.exception("The planner UI record failed")


def _document_type(name: str) -> str:
    """Documents (uploads, samples) are PDF or plain text, never a type the browser runs (HTML, SVG, script)."""
    return "application/pdf" if Path(name).suffix.lower() == ".pdf" else PLAIN_TEXT


def _file(folder: Path, name: str, document: bool = False) -> responses.Response:
    """A file inside folder, never outside it. ``document``: served as PDF or plain text only."""
    path = (folder / name).resolve()
    if folder.resolve() not in path.parents or not path.is_file():
        raise fastapi.HTTPException(404, "unknown path")
    if document:
        media = _document_type(path.name)
    else:
        media = TEXT_TYPES.get(path.suffix.lower()) or mimetypes.guess_type(path.name)[0] or "application/octet-stream"
    return responses.FileResponse(path, media_type=media, headers={"Cache-Control": "no-cache", **NOSNIFF},
                                  content_disposition_type="inline")


class FileIn(pydantic.BaseModel):
    name: str = ""
    content_base64: str = ""


class MessageIn(pydantic.BaseModel):
    text: str = ""
    files: list[FileIn] = pydantic.Field(default_factory=list)


class RunIn(pydantic.BaseModel):
    run_id: int | None = None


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

    # The planner UI. Read-only views, except /ui/approve and /ui/discard, which act on the open proposal.
    # The read-only views do not take the agent's lock, so the page can follow a call while it runs.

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
        return _file(SAMPLES, name, document=True)

    @app.get("/ui/file/{run}/{name}", include_in_schema=False)
    def attachment(run: int, name: str) -> responses.Response:
        content = session.files.get(f"{run}/{name}")
        if content is None:
            raise fastapi.HTTPException(404, "unknown file")
        return responses.Response(content, media_type=_document_type(name),
                                  headers={"Content-Disposition": "inline", **NOSNIFF})

    def current(run_id: int) -> None:
        """Raise 409 unless the open proposal is the one of run ``run_id``. Call under the agent's lock."""
        if state.pending is None or session.pending_run_of(state.pending) != run_id:
            raise fastapi.HTTPException(409, STALE)

    @app.post("/ui/approve", include_in_schema=False)
    def ui_approve(body: RunIn) -> dict:
        ready()
        with state.lock:
            current(body.run_id)
            result = state.approve()
            _quietly(session.approved_change, True)
            return result

    @app.post("/ui/discard", include_in_schema=False)
    def discard(body: RunIn) -> dict:
        with state.lock:
            current(body.run_id)
            state.pending = None
            _quietly(session.discarded)
        return {"status": "ok"}

    # Bonus track B: from an outside signal to a rule. Reading news and replies changes nothing;
    # a candidate from a reply becomes active only through POST /approve.

    @app.get("/signals/news")
    def signal_news() -> dict:
        with state.lock:
            return state.signal_news()

    @app.post("/signals/news/{news_id}/assess")
    def assess_news(news_id: str) -> dict:
        with state.lock:
            try:
                return state.assess_news(news_id)
            except KeyError as error:
                raise fastapi.HTTPException(404, f"No news item {news_id}.") from error

    @app.get("/signals/replies")
    def signal_replies() -> dict:
        with state.lock:
            return state.supplier_replies()

    @app.post("/signals/replies/{reply_id}/read")
    def read_reply(reply_id: str) -> dict:
        with state.lock:
            try:
                return state.read_reply(reply_id)
            except KeyError as error:
                raise fastapi.HTTPException(404, f"No supplier reply {reply_id}.") from error

    @app.post("/signals/candidates/{candidate_id}/propose")
    def propose_candidate(candidate_id: str) -> dict:
        ready()
        with state.lock:
            try:
                candidate = state._candidate(candidate_id)  # noqa: SLF001 - 404 before anything is recorded
            except KeyError as error:
                raise fastapi.HTTPException(404, f"No candidate {candidate_id}. Read its reply first.") from error
            # Recorded like a message, so the planner UI links the proposal (and a later approve) to this call.
            _quietly(session.begin, f"Propose from the reply of {candidate.supplier}: {candidate.description}", [],
                     "supplier_reply", candidate_id)
            _quietly(session.step, "reply", "Took the constraint from the supplier's reply", candidate.quote)
            try:
                reply = state.propose_candidate(candidate_id)
            except Exception:  # noqa: BLE001 - always answer with a valid reply.
                LOGGER.exception("Proposing a candidate failed")
                state.pending = None
                reply = {"type": "decline", "text": "An internal error stopped me from proposing this rule. No rule was changed."}
            finally:
                state.trace = None
            _quietly(session.finish, reply)
            return reply

    @app.post("/signals/candidates/{candidate_id}/reject")
    def reject_candidate(candidate_id: str) -> dict:
        with state.lock:
            had_pending = state.pending is not None
            try:
                reply = state.reject_candidate(candidate_id)
            except KeyError as error:
                raise fastapi.HTTPException(404, f"No candidate {candidate_id}. Read its reply first.") from error
            if had_pending and state.pending is None:
                _quietly(session.discarded)  # the rejected constraint was the open proposal
            return reply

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
