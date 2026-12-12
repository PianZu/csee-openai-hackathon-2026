"""Settings from the environment. The final test sets DB_PATH, PORT and OPENAI_API_KEY."""

import dataclasses
import os
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _state_dir(db_path: Path) -> Path:
    """Return a writable folder for our state, next to the database if possible."""
    for folder in (db_path.parent, Path(tempfile.gettempdir())):
        if os.access(folder, os.W_OK):
            return folder
    return Path(tempfile.gettempdir())


@dataclasses.dataclass(frozen=True)
class Settings:
    """All settings of the service."""

    db_path: Path
    port: int
    api_key: str | None
    model: str
    fallback_model: str
    reasoning_effort: str
    llm_timeout: float
    cache_path: Path
    solver_workers: int
    solver_time: float
    basic_solver_time: float
    solver_max_seconds: float
    refine_gap: float
    refine_budget: float
    verify: bool
    planner_log: Path | None = None


def load() -> Settings:
    """Read the settings from the environment."""
    db_path = Path(os.environ.get("DB_PATH", ROOT / "data" / "db.sqlite"))
    return Settings(
        db_path=db_path,
        port=int(os.environ.get("PORT", "8000")),
        api_key=os.environ.get("OPENAI_API_KEY") or None,
        model=os.environ.get("OPENAI_MODEL", "gpt-6.2-sol"),
        fallback_model=os.environ.get("OPENAI_FALLBACK_MODEL", "gpt-5.6-sol"),
        reasoning_effort=os.environ.get("OPENAI_REASONING_EFFORT", "medium"),
        llm_timeout=float(os.environ.get("LLM_TIMEOUT", "90")),
        cache_path=Path(os.environ.get("AGNES_CACHE", _state_dir(db_path) / "agnes_llm_cache.sqlite")),
        solver_workers=int(os.environ.get("SOLVER_WORKERS", "4")),
        solver_time=float(os.environ.get("SOLVER_TIME", "40")),
        basic_solver_time=float(os.environ.get("BASIC_SOLVER_TIME", "60")),
        solver_max_seconds=float(os.environ.get("SOLVER_MAX_SECONDS", "150")),
        refine_gap=float(os.environ.get("REFINE_GAP", "0.01")),
        refine_budget=float(os.environ.get("REFINE_BUDGET", "150")),
        verify=os.environ.get("AGNES_VERIFY", "1") != "0",
        planner_log=_planner_log(),
    )


def _planner_log() -> Path | None:
    """The planner log for bonus track A; PLANNER_LOG="" turns the finder off."""
    value = os.environ.get("PLANNER_LOG")
    if value is None:
        return ROOT / "bonus" / "a_planner_changes" / "suggestion_log.csv"
    return Path(value) if value else None
