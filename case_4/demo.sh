#!/usr/bin/env bash
# VM-A, только тестовая БД и тестовые чаты. Сервисы уже запущены.
set +x
set -euo pipefail
cd "$(dirname -- "$0")"

fail() {
    echo "$1" >&2
    exit 1
}

if (( $# > 1 )) || [[ $# == 1 && $1 != --check ]]; then
    fail "Запуск: ./demo.sh [--check]"
fi

env_file="$HOME/.config/zunami/backend.env"
[[ -r "$env_file" ]] || fail "Нет доступа к backend.env на VM-A. См. infra/TELEGRAM.md."
compose() {
    docker compose --env-file "$env_file" \
        -f infra/vm-a/compose.backend.yaml -f infra/vm-a/compose.telegram.yaml "$@"
}

# Адрес берём у работающего контейнера, без чтения секретов из файла в shell.
address=$(compose port api 8000) || fail "Не найден опубликованный порт API на VM-A."
[[ $address =~ ^[0-9.]+:[0-9]+$ ]] || fail "Ожидается опубликованный IPv4-адрес API."
api="http://$address"
site="http://127.0.0.1:${WEB_PORT:-5500}"
latest="/api/v1/objects/vm-sim.api/latest"
export NO_PROXY='*' no_proxy='*'

get() {
    curl -fsS --max-time 10 "$1"
}

echo "Проверяю API, сайт и доступ Telegram-воркера к ленте..."
get "$api/readyz" >/dev/null || fail "API не готов. Проверьте api и postgres."
get "$site/readyz" >/dev/null || fail "Проверьте run.py и MONITOR_API на VM-A."
get "$site$latest" >/dev/null || fail "Сайт не видит vm-sim.api. Проверьте seed."

# Секреты Telegram и worker остаются внутри worker. Запрос только к ленте ZUNAMI.
compose exec -T worker python - <<'PY' || fail "Проверьте worker по infra/TELEGRAM.md."
import os
from pathlib import Path

from alerting.telegram_bot.feed import FeedClient, FeedError

if b"--demo-only" in Path("/proc/1/cmdline").read_bytes().split(b"\0"):
    raise SystemExit("В режиме --demo-only воркер не читает ленту.")
client = FeedClient(os.environ["ZUNAMI_API_URL"], os.environ["ZUNAMI_WORKER_TOKEN"])
try:
    client.page(0)
except FeedError as error:
    raise SystemExit(str(error))
if os.getenv("TELEGRAM_DEVOPS_CHAT_ID"):
    print("Включена отправка копий во второй чат.")
PY

ZUNAMI_SIM_TOKEN=$(compose exec -T api printenv AGENT_SIM_TOKEN) || fail "Нет AGENT_SIM_TOKEN."
[[ -n "$ZUNAMI_SIM_TOKEN" ]] || fail "Пустой токен sim."
export ZUNAMI_SIM_TOKEN
python3 - "$api" <<'PY'
import os
import sys

from tools.api_client import request

settings = request(sys.argv[1], "sources/sim/settings", os.environ["ZUNAMI_SIM_TOKEN"])
print(f"Интервал sim — {settings['interval_seconds']} с.")
PY

if [[ ${1:-} == --check ]]; then
    echo "Проверки пройдены. Метрики не отправлялись, доставка Telegram не проверялась."
    exit 0
fi

echo "Тестовый стенд. Восемь точек сохранятся в БД, алерты пойдут во все настроенные чаты."
echo "На сайте выберите «Сценарий CPU» (vm-sim.api), период «5 мин»."
python3 -m simulator.replay --url "$api" --live
unset ZUNAMI_SIM_TOKEN

actual=$(get "$api$latest")
visible=$(get "$site$latest")
[[ "$actual" == "$visible" ]] || fail "Данные сайта отличаются от API. Проверьте MONITOR_API."
echo "Сценарий завершён. Последний замер на сайте совпадает с API."
echo "Проверьте в Telegram два открытия и два закрытия инцидента vm-sim.api."
