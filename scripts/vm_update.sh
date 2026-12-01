#!/usr/bin/env bash
# Build the demo image and (re)start its container on a Linux VM.
#
#   ./scripts/vm_update.sh             pull the latest main, rebuild, restart
#   ./scripts/vm_update.sh --no-pull   rebuild and restart the code already checked out
#
# The new image is built before the old container is stopped, so the demo is only
# down for the few seconds the swap takes. Recorded races live in the Docker volume
# aacp-state and survive updates. Set AACP_HOST_PORT to serve on a port other than 80.
set -euo pipefail

cd "$(dirname "$0")/.."
SUDO=sudo
[ "$(id -u)" = 0 ] && SUDO=
PORT="${AACP_HOST_PORT:-80}"

if [ "${1:-}" != "--no-pull" ]; then
  git pull --ff-only
fi

echo "Building the image (a few minutes the first time)..."
$SUDO docker build -t aacp .

$SUDO docker rm -f aacp >/dev/null 2>&1 || true
$SUDO docker run -d --name aacp --restart unless-stopped \
  -p "$PORT:8000" -v aacp-state:/app/.aacp-state aacp >/dev/null

printf "Waiting for the app to start"
for _ in $(seq 1 90); do
  if curl -sf "http://localhost:$PORT/healthz" >/dev/null; then
    echo " - up."
    curl -s "http://localhost:$PORT/healthz"; echo
    $SUDO docker image prune -f >/dev/null  # drop the previous build's image
    echo "Open http://<this VM's public IP or DNS name>$( [ "$PORT" = 80 ] || echo ":$PORT" )/"
    exit 0
  fi
  printf "."
  sleep 2
done
echo
echo "The app did not answer within 3 minutes. Recent logs:" >&2
$SUDO docker logs aacp --tail 30 >&2
exit 1
