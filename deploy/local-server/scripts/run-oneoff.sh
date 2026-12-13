#!/bin/bash
# 앱 이미지로 일회성 명령 실행 (마이그레이션, 관리자 생성, 보정 스크립트 등)
# 사용법: deploy/local-server/scripts/run-oneoff.sh <이미지> <명령> [인자...]
#   예) run-oneoff.sh babba-api:latest alembic current
# 저장소의 scripts/ 디렉터리를 /app/scripts 로 마운트하고, 호출 환경의 ONEOFF_* 변수를 접두사 없이 전달한다.

set -euo pipefail

if [ $# -lt 2 ]; then
  echo "사용법: $0 <이미지> <명령> [인자...]"
  exit 1
fi

IMAGE="$1"
shift
ENV_FILE="${BABBA_ENV_FILE:-/opt/babba/.env}"
REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/../../.." && pwd)"

extra_env=()
while IFS='=' read -r name _; do
  extra_env+=("-e" "${name#ONEOFF_}=${!name}")
done < <(env | grep -E '^ONEOFF_[A-Z0-9_]+=' || true)

docker run --rm \
  --env-file "$ENV_FILE" \
  "${extra_env[@]}" \
  -e PYTHONPATH=/app \
  --add-host=host.docker.internal:host-gateway \
  -v "${REPO_ROOT}/scripts:/app/scripts:ro" \
  --entrypoint "$1" \
  "$IMAGE" "${@:2}"
