"""Read-only tools the agent can call while it interprets a message.

The attachments of the current message come in through the run config (config["configurable"]["attachments"],
a dict of file name -> bytes), so they never sit in the graph state and the tools need no global state.
"""

from datetime import date, timedelta

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool

from agent.documents import DocumentError, extract_text

PLANNING_START = date(2027, 1, 4)  # Monday of week 1, as in the Settings table
PLANNING_WEEKS = 13


def week_calendar() -> str:
    lines = []
    for week in range(1, PLANNING_WEEKS + 1):
        monday = PLANNING_START + timedelta(weeks=week - 1)
        lines.append(f"week {week}: Mon {monday:%d %b %Y} - Sun {monday + timedelta(days=6):%d %b %Y}")
    return "\n".join(lines)


def _attachments(config: RunnableConfig) -> dict[str, bytes]:
    return config.get("configurable", {}).get("attachments") or {}


@tool
def list_attachments(config: RunnableConfig) -> str:
    """List the files attached to the planner's current message, with type and size."""
    files = _attachments(config)
    if not files:
        return "The message has no attachments."
    return "\n".join(f"- {name} ({len(content):,} bytes)" for name, content in files.items())


@tool
def read_attachment(name: str, config: RunnableConfig) -> str:
    """Read one attached file (.txt, .eml, .csv or .pdf) as plain text.

    Emails show their headers and the whole thread, tables show one row per line with column = value,
    PDFs show the text of each page.
    """
    files = _attachments(config)
    if name not in files:
        return f"No attachment named {name!r}. Attached files: {', '.join(files) or 'none'}."
    try:
        return extract_text(name, files[name])
    except DocumentError as error:
        return f"The file {name} cannot be read: {error}."


@tool
def weeks_for_dates(start_date: str, end_date: str) -> str:
    """Planning weeks (1-13 of 2027, Monday to Sunday) that overlap a date range. Dates as YYYY-MM-DD, inclusive.

    Use it for every rule that names dates, e.g. a closure from 25 January to 7 February.
    """
    try:
        start, end = date.fromisoformat(start_date), date.fromisoformat(end_date)
    except ValueError as error:
        return f"Invalid date: {error}. Use YYYY-MM-DD."
    if end < start:
        return "The end date is before the start date."
    weeks, partial = [], []
    for week in range(1, PLANNING_WEEKS + 1):
        monday = PLANNING_START + timedelta(weeks=week - 1)
        sunday = monday + timedelta(days=6)
        if monday <= end and start <= sunday:
            weeks.append(week)
            if not (start <= monday and sunday <= end):
                partial.append(week)
    if not weeks:
        return f"No planning week overlaps {start_date} to {end_date} (the plan covers {week_calendar().splitlines()[0]} to week 13)."
    text = f"Weeks {', '.join(map(str, weeks))} overlap {start_date} to {end_date}."
    if partial:
        text += f" Only partly covered: week {', '.join(map(str, partial))}."
    return text


TOOLS = [list_attachments, read_attachment, weeks_for_dates]
