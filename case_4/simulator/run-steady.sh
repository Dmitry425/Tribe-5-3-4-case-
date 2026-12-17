#!/usr/bin/env bash

set +x
set -euo pipefail

cd "$(dirname "$0")/.."

scenario="${1:-normal}"

case "$scenario" in
    normal|incident) ;;
    *) echo "Режим: normal или incident"; exit 1 ;;
esac

compose() {
    docker compose \
        --env-file "$HOME/.config/zunami/backend.env" \
        -f infra/vm-a/compose.backend.yaml \
        -f infra/vm-a/compose.telegram.yaml "$@"
}

address=$(compose port api 8000)

ZUNAMI_SIM_TOKEN=$(compose exec -T api printenv AGENT_SIM_TOKEN)

[[ -n "$ZUNAMI_SIM_TOKEN" ]] || exit 1

export ZUNAMI_SIM_TOKEN

umask 077
mkdir -p "$HOME/.local/state/zunami-sim"

exec flock -n "$HOME/.local/state/zunami-sim/steady.lock" \
    "$HOME/zunami-agent/.venv/bin/python" \
    -m simulator.steady \
    --url "http://$address" \
    --scenario "$scenario"
