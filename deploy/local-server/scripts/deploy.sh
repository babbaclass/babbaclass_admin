#!/bin/bash
# 이미지 빌드 → 마이그레이션 → 컨테이너 교체 → 헬스 체크. 실패하면 이전 이미지로 되돌린다.
# 사용법: deploy/local-server/scripts/deploy.sh [이미지 태그]   (저장소 루트에서 실행)

set -euo pipefail

TAG="${1:-$(git rev-parse --short HEAD)}"
ENV_FILE="${BABBA_ENV_FILE:-/opt/babba/.env}"
CONTAINER="${BABBA_CONTAINER:-babba-api}"
PORT="${BABBA_PORT:-8080}"
IMAGE="babba-api:${TAG}"
KEEP_IMAGES=5

if [ ! -f "$ENV_FILE" ]; then
  echo "❌ 환경 변수 파일이 없습니다: $ENV_FILE"
  exit 1
fi

run_container() {
  docker run -d --name "$CONTAINER" \
    --restart unless-stopped \
    --env-file "$ENV_FILE" \
    --add-host=host.docker.internal:host-gateway \
    --log-opt max-size=50m --log-opt max-file=5 \
    -p "127.0.0.1:${PORT}:8080" \
    "$1" >/dev/null
}

wait_healthy() {
  for i in $(seq 1 30); do
    if curl -fsS -o /dev/null "http://127.0.0.1:${PORT}/"; then
      return 0
    fi
    sleep 2
  done
  return 1
}

echo "▶ 이미지 빌드: $IMAGE"
docker build -t "$IMAGE" -t babba-api:latest .

echo "▶ Alembic 마이그레이션"
docker run --rm --env-file "$ENV_FILE" \
  --add-host=host.docker.internal:host-gateway \
  --entrypoint alembic "$IMAGE" upgrade head

PREVIOUS_IMAGE="$(docker inspect --format '{{.Config.Image}}' "$CONTAINER" 2>/dev/null || true)"

echo "▶ 컨테이너 교체 (이전: ${PREVIOUS_IMAGE:-없음})"
docker rm -f "$CONTAINER" >/dev/null 2>&1 || true
run_container "$IMAGE"

if wait_healthy; then
  echo "✓ 배포 완료: $IMAGE"
else
  echo "❌ 헬스 체크 실패"
  docker logs --tail 100 "$CONTAINER" || true
  if [ -n "$PREVIOUS_IMAGE" ] && [ "$PREVIOUS_IMAGE" != "$IMAGE" ]; then
    echo "↩ 이전 이미지로 롤백: $PREVIOUS_IMAGE"
    docker rm -f "$CONTAINER" >/dev/null 2>&1 || true
    run_container "$PREVIOUS_IMAGE"
    wait_healthy && echo "✓ 롤백 완료" || echo "❌ 롤백 후에도 헬스 체크 실패"
  fi
  exit 1
fi

# 최근 이미지 몇 개만 남기고 정리 (롤백용)
docker images babba-api --format '{{.Tag}} {{.CreatedAt}}' \
  | grep -v '^latest ' | sort -k2 -r | awk -v keep="$KEEP_IMAGES" 'NR>keep {print $1}' \
  | while read -r old_tag; do
      [ "babba-api:${old_tag}" = "$IMAGE" ] && continue
      docker rmi "babba-api:${old_tag}" >/dev/null 2>&1 || true
    done
docker image prune -f >/dev/null
