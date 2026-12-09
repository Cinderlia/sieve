#!/usr/bin/env bash
#
# Build every test container in testcases/ in one go.
#
# Usage:
#   ./testcases/build_all.sh                  # build all test cases
#   ./testcases/build_all.sh dvwa phpbb       # build only the given ones
#   PROXY=<proxy-url> ./testcases/build_all.sh
#
# Every container is built as sieve/<name> from testcases/<name>/Dockerfile.
# The build context is testcases/<name>/, so sources, configurations and
# SQL dumps stay in the directory they are documented in.
#
# Four targets download their application during the build (bwapp, dvwa,
# openemr, xvwa); they are built with the host network, and with the proxy
# from the PROXY environment variable when one is set. The other eight are
# fully offline.
#
# If the prerequisite runtime image (sieve/php7run) does not exist, the
# script first runs docker/build.sh, which builds the base images.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
TESTCASES_DIR="$ROOT/testcases"
PREFIX="sieve"
RUNTIME_IMAGE="${PREFIX}/php7run"
PROXY="${PROXY:-}"

# name|needs-network
ALL_TARGETS=(
    "bwapp|1"
    "das|0"
    "drupal|0"
    "dvwa|1"
    "joomla|0"
    "maxsite|0"
    "openemr|1"
    "oscommerce|0"
    "phpbb|0"
    "rconfig|0"
    "wordpress|0"
    "xvwa|1"
)

# Optional positional arguments select a subset.
SELECTED=("$@")

target_selected() {
    local name="$1"
    [[ ${#SELECTED[@]} -eq 0 ]] && return 0
    local wanted
    for wanted in "${SELECTED[@]}"; do
        [[ "$wanted" == "$name" ]] && return 0
    done
    return 1
}

# ---------------------------------------------------------------------------
# 0. Sanity: test case directories exist
# ---------------------------------------------------------------------------
for entry in "${ALL_TARGETS[@]}"; do
    name="${entry%%|*}"
    if ! target_selected "$name"; then
        continue
    fi
    if [[ ! -f "$TESTCASES_DIR/$name/Dockerfile" ]]; then
        echo "error: no Dockerfile for test case '$name' in $TESTCASES_DIR/$name" >&2
        exit 1
    fi
done

# ---------------------------------------------------------------------------
# 1. Prerequisite runtime image: build it when missing
# ---------------------------------------------------------------------------
if ! docker image inspect "$RUNTIME_IMAGE" >/dev/null 2>&1; then
    echo "==> $RUNTIME_IMAGE is missing; building the base images with docker/build.sh"
    # docker/build.sh fetches php-src and xdebug with git; they need the proxy
    # when GitHub is not directly reachable (same reason as the network targets).
    HTTPS_PROXY="$PROXY" HTTP_PROXY="$PROXY" https_proxy="$PROXY" http_proxy="$PROXY" \
        bash "$ROOT/docker/build.sh"
else
    echo "==> runtime image $RUNTIME_IMAGE present"
fi

# ---------------------------------------------------------------------------
# 2. Network check for the targets that download during the build
# ---------------------------------------------------------------------------
needs_network=false
for entry in "${ALL_TARGETS[@]}"; do
    name="${entry%%|*}"
    net="${entry##*|}"
    if [[ "$net" == "1" ]] && target_selected "$name"; then
        needs_network=true
        break
    fi
done

if [[ "$needs_network" == true && -n "$PROXY" ]]; then
    echo "==> checking proxy $PROXY"
    if ! curl -fsS -o /dev/null --max-time 10 -x "$PROXY" https://github.com; then
        echo "error: proxy $PROXY is not reachable." >&2
        echo "       The network targets (bwapp, dvwa, openemr, xvwa) need it" >&2
        echo "       to download their application. Set PROXY=... and retry." >&2
        exit 1
    fi
    echo "==> proxy reachable"
fi

# ---------------------------------------------------------------------------
# 3. Build
# ---------------------------------------------------------------------------
built=()
for entry in "${ALL_TARGETS[@]}"; do
    name="${entry%%|*}"
    net="${entry##*|}"

    if ! target_selected "$name"; then
        continue
    fi

    args=()
    if [[ "$net" == "1" ]]; then
        args+=(--allow network.host)
        if [[ -n "$PROXY" ]]; then
            args+=(
                --build-arg "http_proxy=$PROXY"
                --build-arg "https_proxy=$PROXY"
            )
        fi
    fi

    echo
    echo "==> [$name] docker build -t $PREFIX/$name -f testcases/$name/Dockerfile testcases/$name"
    if docker build "${args[@]}" \
        -t "$PREFIX/$name" \
        -f "$TESTCASES_DIR/$name/Dockerfile" \
        "$TESTCASES_DIR/$name"; then
        built+=("$name")
    else
        echo
        echo "FAILED: $name" >&2
        exit 1
    fi
done

# ---------------------------------------------------------------------------
# 4. Summary
# ---------------------------------------------------------------------------
echo
echo "=== Built images (${#built[@]}) ==="
for name in "${built[@]}"; do
    docker images --format '{{.Repository}}:{{.Tag}}  {{.ID}}  {{.Size}}' "$PREFIX/$name"
done
