#!/usr/bin/env bash
# Manage the local SearXNG search engine used by tools/web.py.
#   tools/searxng.sh start | stop | status | logs
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/.." && pwd)"
NAME=research-searxng
IMAGE=searxng/searxng:2026.12.1-21ec6283b
PORT=8888
SECRET_FILE="$ROOT/.cache/searxng-secret"

case "${1:-status}" in
  start)
    command -v docker >/dev/null || { echo "Docker is required (OrbStack or Docker Desktop)."; exit 1; }
    mkdir -p "$ROOT/.cache"
    [[ -s "$SECRET_FILE" ]] || openssl rand -hex 32 > "$SECRET_FILE"
    if docker ps -a --format '{{.Names}}' | grep -qx "$NAME"; then
      docker start "$NAME" >/dev/null
    else
      docker run -d --name "$NAME" --restart unless-stopped \
        -p "127.0.0.1:$PORT:8080" \
        -v "$ROOT/searxng/settings.yml:/etc/searxng/settings.yml:ro" \
        -e "SEARXNG_SECRET=$(cat "$SECRET_FILE")" \
        -e "SEARXNG_BASE_URL=http://127.0.0.1:$PORT/" \
        "$IMAGE" >/dev/null
    fi
    for _ in $(seq 1 30); do
      curl -fs "http://127.0.0.1:$PORT/healthz" >/dev/null 2>&1 && { echo "SearXNG running at http://127.0.0.1:$PORT"; exit 0; }
      sleep 1
    done
    echo "SearXNG did not become healthy; see: tools/searxng.sh logs"; exit 1 ;;
  stop)   docker stop "$NAME" >/dev/null && echo "stopped" ;;
  status) curl -fs "http://127.0.0.1:$PORT/healthz" >/dev/null 2>&1 && echo "running on :$PORT" || echo "not running" ;;
  logs)   docker logs --tail 50 "$NAME" ;;
  *) echo "usage: $0 start|stop|status|logs"; exit 2 ;;
esac
