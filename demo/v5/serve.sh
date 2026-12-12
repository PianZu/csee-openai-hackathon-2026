#!/usr/bin/env bash
# Start a service for recording video 5: a copy of the database (the repo's db.sqlite stays untouched), the model
# cache, and longer solver limits. With the default limits a busy laptop (headless Chrome recording at the same time)
# ran into the time limit, and Agnes answered "could not find a plan within the time limit" instead of a proposal.
#
#   demo/v5/serve.sh            # service on :8013, then: demo/v5/record_app.py --url http://localhost:8013
set -euo pipefail
cd "$(dirname "$0")/../.."
set -a; . ./.env; set +a
DB="${TMPDIR:-/tmp}/agnes-demo.sqlite"
cp data/db.sqlite "$DB"
DB_PATH="$DB" AGNES_CACHE="${TMPDIR:-/tmp}/agnes_llm_cache.sqlite" PORT="${PORT:-8013}" \
  SOLVER_WORKERS=6 SOLVER_TIME=120 SOLVE_TIME=180 SOLVER_MAX_SECONDS=420 BASIC_SOLVER_TIME=120 \
  exec .venv/bin/python -m app.main
