"""Checks that the OpenAI key and model work for our use case.

Lists the available "sol" models, then sends one rule to the chosen model with
reasoning effort "medium" and a strict JSON schema, as the service will do.

The key is read only from the OPENAI_API_KEY environment variable. Locally,
export it from the ignored .key-file first, for example:

    export OPENAI_API_KEY="$(grep -oE 'sk-[A-Za-z0-9_-]+' .key-file)"
    .venv/bin/python scripts/check_openai.py [--model MODEL] [--effort medium] [--list-all]
"""

import argparse
import json
import os
import sys
import time

import openai

RULE_SCHEMA = {
    "type": "object",
    "additionalProperties": False,
    "required": ["kind", "category", "days", "quote"],
    "properties": {
        "kind": {"type": "string", "enum": ["min_stock", "max_stock_on_arrival", "order_block"]},
        "category": {"type": ["string", "null"]},
        "days": {"type": ["integer", "null"]},
        "quote": {"type": "string"},
    },
}


def main() -> int:
    """Runs the check and returns the exit code: 0 ok, 1 setup problem, 2 wrong result."""
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--model", default=os.environ.get("OPENAI_MODEL"), help="model id (default: OPENAI_MODEL)")
    parser.add_argument("--effort", default=os.environ.get("OPENAI_REASONING_EFFORT", "medium"))
    parser.add_argument("--list-all", action="store_true", help="print every model id the key can use")
    arguments = parser.parse_args()

    if not os.environ.get("OPENAI_API_KEY"):
        print("OPENAI_API_KEY is not set in the environment.", file=sys.stderr)
        return 1
    client = openai.OpenAI()

    model_ids = sorted(model.id for model in client.models.list())
    if arguments.list_all:
        print(f"{len(model_ids)} models:", ", ".join(model_ids))
    sol_models = [model_id for model_id in model_ids if "sol" in model_id and "healthcare" not in model_id]
    print("Available 'sol' models:", ", ".join(sol_models) or "none")
    model = arguments.model or (sol_models[-1] if sol_models else None)
    if model is None:
        print("No model given and no 'sol' model found.", file=sys.stderr)
        return 1

    started = time.monotonic()
    response = client.responses.create(
        model=model,
        reasoning={"effort": arguments.effort},
        input=[
            {"role": "system", "content": "Turn the planner's business rule into the JSON schema."},
            {"role": "user", "content": "Keep 30 days of safety stock for all drinks."},
        ],
        text={"format": {"type": "json_schema", "name": "rule", "schema": RULE_SCHEMA, "strict": True}},
    )
    seconds = time.monotonic() - started
    rule = json.loads(response.output_text)
    print(f"Model {response.model}, effort {arguments.effort}: {seconds:.1f} s, "
          f"{response.usage.input_tokens} in / {response.usage.output_tokens} out tokens")
    print("Rule:", json.dumps(rule))
    expected = {"kind": "min_stock", "category": "Drinks", "days": 30}
    matches = all(str(rule[key]).lower() == str(value).lower() for key, value in expected.items())
    print("Result matches the expected rule." if matches else f"Unexpected result, expected {expected}.")
    return 0 if matches else 2


if __name__ == "__main__":
    sys.exit(main())
