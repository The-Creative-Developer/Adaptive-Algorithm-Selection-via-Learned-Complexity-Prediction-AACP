#!/usr/bin/env bash
# One-time setup of the demo on a fresh Ubuntu VM (e.g. Azure, see README).
#
#   git clone <this repository> aacp && cd aacp && ./scripts/vm_setup.sh
#
# Adds 2 GB of swap on small VMs (so the image build cannot run out of memory),
# installs Docker if it is missing, then builds and starts the app with
# scripts/vm_update.sh. Safe to run again.
set -euo pipefail

cd "$(dirname "$0")/.."
SUDO=sudo
[ "$(id -u)" = 0 ] && SUDO=

mem_mb=$(awk '/MemTotal/ {print int($2 / 1024)}' /proc/meminfo)
if [ "$mem_mb" -lt 3000 ] && ! swapon --show | grep -q .; then
  echo "Adding 2 GB of swap (this VM has ${mem_mb} MB of memory)..."
  $SUDO fallocate -l 2G /swapfile
  $SUDO chmod 600 /swapfile
  $SUDO mkswap /swapfile >/dev/null
  $SUDO swapon /swapfile
  grep -q '^/swapfile ' /etc/fstab || echo '/swapfile none swap sw 0 0' | $SUDO tee -a /etc/fstab >/dev/null
fi

if ! command -v docker >/dev/null; then
  echo "Installing Docker..."
  curl -fsSL https://get.docker.com | $SUDO sh
fi

exec ./scripts/vm_update.sh --no-pull
