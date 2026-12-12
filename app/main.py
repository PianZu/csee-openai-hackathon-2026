"""HTTP service for the final test: the six calls of INTERFACE.md.

Run locally: python -m app.main
"""

import logging
import threading

import fastapi
import pydantic
import uvicorn
from fastapi import responses

from app import agent, config

LOGGER = logging.getLogger(__name__)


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
        return {"status": "ok"}

    @app.post("/message")
    def message(body: MessageIn) -> dict:
        ready()
        with state.lock:
            try:
                return state.message(body.text, [file.model_dump() for file in body.files])
            except Exception:  # noqa: BLE001 - the interface must always answer with a valid reply.
                LOGGER.exception("Message failed")
                state.pending = None
                return {"type": "decline", "text": "An internal error stopped me from handling this rule. No rule was changed."}

    @app.post("/approve")
    def approve() -> dict:
        ready()
        with state.lock:
            return state.approve()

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
            try:
                return state.propose_finding(finding_id, body.weeks if body else None)
            except KeyError as error:
                raise fastapi.HTTPException(404, f"No finding {finding_id}.") from error
            except Exception:  # noqa: BLE001 - always answer with a valid reply.
                LOGGER.exception("Proposing a finding failed")
                state.pending = None
                return {"type": "decline", "text": "An internal error stopped me from proposing this finding. No rule was changed."}

    @app.post("/discoveries/{finding_id}/reject")
    def reject_discovery(finding_id: str) -> dict:
        with state.lock:
            try:
                return state.reject_finding(finding_id)
            except KeyError as error:
                raise fastapi.HTTPException(404, f"No finding {finding_id}.") from error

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
                return state.propose_candidate(candidate_id)
            except KeyError as error:
                raise fastapi.HTTPException(404, f"No candidate {candidate_id}. Read its reply first.") from error
            except Exception:  # noqa: BLE001 - always answer with a valid reply.
                LOGGER.exception("Proposing a candidate failed")
                state.pending = None
                return {"type": "decline", "text": "An internal error stopped me from proposing this rule. No rule was changed."}

    @app.post("/signals/candidates/{candidate_id}/reject")
    def reject_candidate(candidate_id: str) -> dict:
        with state.lock:
            try:
                return state.reject_candidate(candidate_id)
            except KeyError as error:
                raise fastapi.HTTPException(404, f"No candidate {candidate_id}. Read its reply first.") from error

    return app


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
    settings = config.load()
    uvicorn.run(create_app(settings), host="0.0.0.0", port=settings.port, log_level="info")


if __name__ == "__main__":
    main()
