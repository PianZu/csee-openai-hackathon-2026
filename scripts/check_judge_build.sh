#!/bin/bash
#
# Fast check of the judge build, without a model key: builds the root Dockerfile, checks the image, runs it
# like the final test (database copy mounted at /data, 4 CPUs, 6 GB) and checks the UI, the data and one
# Track A finding end to end. Removes only its own container, image tag and temporary folder.
#
# Usage: scripts/check_judge_build.sh [image-tag]

set -euo pipefail

REPO_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
readonly REPO_DIR
readonly RUN_ID="judge-check-$$"
readonly HEALTH_TIMEOUT_SECONDS=300

tag="${1:-${RUN_ID}:latest}"
remove_tag='false'
work_dir=''

err() {
  echo "[$(date +'%H:%M:%S')] $*" >&2
}

cleanup() {
  docker rm -f "${RUN_ID}" >/dev/null 2>&1 || true
  if [[ "${remove_tag}" == 'true' ]]; then
    docker rmi "${tag}" >/dev/null 2>&1 || true
  fi
  if [[ -n "${work_dir}" ]]; then
    rm -rf -- "${work_dir}"
  fi
}

free_port() {
  python3 -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])'
}

wait_for_health() {
  local url="$1"
  local deadline=$((SECONDS + HEALTH_TIMEOUT_SECONDS))
  until curl -fsS "${url}/health" >/dev/null 2>&1; do
    if ((SECONDS > deadline)); then
      err "no /health 200 within ${HEALTH_TIMEOUT_SECONDS} s"
      docker logs --tail 30 "${RUN_ID}" >&2 || true
      return 1
    fi
    if [[ -z "$(docker ps -q --filter "name=^${RUN_ID}$")" ]]; then
      err 'the container stopped'
      docker logs --tail 30 "${RUN_ID}" >&2 || true
      return 1
    fi
    sleep 2
  done
}

main() {
  trap cleanup EXIT
  if [[ $# -eq 0 ]]; then
    remove_tag='true'
  fi

  echo "build: ${tag}"
  docker build -q -t "${tag}" "${REPO_DIR}" >/dev/null
  local entry
  entry="$(docker image inspect -f '{{json .Config.Cmd}}' "${tag}")"
  if [[ "${entry}" != '["python","-m","app.main"]' ]]; then
    err "unexpected entry point: ${entry}"
    return 1
  fi
  docker run --rm --entrypoint python "${tag}" scripts/check_judge_build.py image

  work_dir="$(mktemp -d)"
  cp "${REPO_DIR}/data/db.sqlite" "${work_dir}/db.sqlite"
  local port
  port="$(free_port)"
  local start_seconds="${SECONDS}"
  # No OPENAI_API_KEY on purpose: this check must not call the model.
  docker run -d --name "${RUN_ID}" --cpus=4 --memory=6g \
    -p "127.0.0.1:${port}:8000" -e PORT=8000 -e DB_PATH=/data/db.sqlite \
    -v "${work_dir}:/data" "${tag}" >/dev/null
  local url="http://127.0.0.1:${port}"
  wait_for_health "${url}"
  echo "health: 200 after $((SECONDS - start_seconds)) s"

  python3 "${REPO_DIR}/scripts/check_judge_build.py" http "${url}" "${work_dir}/db.sqlite"
  echo 'judge build: all checks passed'
}

main "$@"
