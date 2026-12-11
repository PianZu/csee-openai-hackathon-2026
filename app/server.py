"""Production entry point for Docker and the local Langfuse stack."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from agent.workflow import interpret  # noqa: E402
from service_skeleton.server import main  # noqa: E402


if __name__ == "__main__":
    main(interpreter=interpret)
