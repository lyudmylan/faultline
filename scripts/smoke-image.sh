#!/bin/sh
# Smoke test of a built image: one command starts the service, no extra file.
# Usage: scripts/smoke-image.sh <image> [host-port]
set -eu

image="$1"
port="${2:-8000}"
name="faultline-smoke-$$"

cleanup() { docker rm --force "$name" > /dev/null 2>&1 || true; }
trap cleanup EXIT

docker run --detach --name "$name" --publish "127.0.0.1:$port:8000" "$image" > /dev/null

status=starting
for _ in $(seq 1 30); do
    status="$(docker inspect --format '{{.State.Health.Status}}' "$name")"
    [ "$status" = "healthy" ] && break
    sleep 1
done
docker logs "$name"
if [ "$status" != "healthy" ]; then
    echo "the container did not report healthy (status: $status)" >&2
    exit 1
fi

curl --fail --silent --show-error "http://127.0.0.1:$port/health"
echo
curl --fail --silent --show-error "http://127.0.0.1:$port/metrics" \
    | grep --quiet '^faultline_chaos_enabled 0$'

# Full downtime: the crash endpoint must stop the container with exit code 1.
curl --fail --silent --show-error "http://127.0.0.1:$port/simulate/crash?delay=0.1"
echo
exit_code="$(docker wait "$name")"
if [ "$exit_code" != "1" ]; then
    echo "expected exit code 1 after /simulate/crash, got $exit_code" >&2
    exit 1
fi
echo "smoke test passed for $image"
