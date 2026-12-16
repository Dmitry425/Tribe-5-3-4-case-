# Публикация топологии ZUNAMI для кейса №3

Выполняйте на ВМ A из папки `case_4/` в Bash. Нужен работающий backend №4
с миграциями, тремя таблицами `netdoc_*` и окружением из
[инструкции стенда](../infra/DEPLOYMENT.md). Сохраните действующие секреты.
Повторять seed, перезапускать API и останавливать сбор метрик не требуется.

## 1. Проверьте стенд

Убедитесь, что в корне проекта доступен файл `backend/publish_topology.py`.
Если получили архив, сверьте версию и перенесите из него этот файл.
Команда ниже подключит его к разовому контейнеру только для чтения.

Адреса `10.77.0.10` и `10.77.0.20` взяты из документации стенда.
Перед запуском сверьте их с частными интерфейсами ВМ A и B. Подтвердите
направление связи `vm-a.web-check → vm-b.echo` по TCP/8082.
Для другой сети исправьте значения в командах.

```bash
VM_A_IP=10.77.0.10
VM_B_IP=10.77.0.20
API="http://$VM_A_IP:8000"
EXPORT="$API/api/v1/integrations/netdoc/topology"
dc() {
  docker compose --env-file "$HOME/.config/zunami/backend.env" \
    -f infra/vm-a/compose.backend.yaml "$@"
}
curl -fsS "$API/readyz"
curl -fsS "http://$VM_B_IP:8082/"
curl -fsS "$API/api/v1/objects" | python3 -m json.tool
curl -fsS "$EXPORT" | python3 -m json.tool
```

Продолжайте после ответа `ok` от API и `vm-b-ok` от Echo.
В каталоге должны быть две ВМ и следующие контейнеры.

| Контейнер | Родитель | Источник |
|---|---|---|
| `vm-a.web-check` | `vm-a` | `agent-a` |
| `vm-b.echo` | `vm-b` | `agent-b` |

Если объекта нет, проверьте агент и метку `io.zunami.object-id`.
Дождитесь регистрации реального контейнера. Скрипт не создаёт объекты каталога.

## 2. Опубликуйте подтверждённые значения

Получите критичность каждого сервиса у его владельца. Допустимы
`low`, `medium`, `high`, `critical`. Уровни из локальной демонстрации
не подтверждены для сервера. Выполняйте в той же сессии Bash.

```bash
read -r -p 'Критичность web-check: ' WEB_LEVEL
read -r -p 'Критичность echo: ' ECHO_LEVEL
test -r backend/publish_topology.py &&
  dc run --rm --no-deps \
    -v "$PWD/backend/publish_topology.py:/srv/zunami/backend/publish_topology.py:ro" \
    api python -m backend.publish_topology \
    --vm-a-ip "$VM_A_IP" --vm-b-ip "$VM_B_IP" \
    --web-check-criticality "$WEB_LEVEL" --echo-criticality "$ECHO_LEVEL"
```

Публикация проходит в одной транзакции. При ошибке изменения откатываются.
Повтор с теми же параметрами безопасен. Если IP или критичность отличаются
от уже опубликованных, сверьте текущий экспорт с владельцами. Только для
согласованного изменения добавьте `--update` в конец команды. Флаг разрешает
менять IP двух ВМ и критичность двух сервисов. Он не переносит сервисы
между ВМ и не удаляет другие записи.

## 3. Проверьте и передайте снимок

```bash
snapshot=$(mktemp -d) &&
  curl -fsS "$EXPORT" -o "$snapshot/topology.json" &&
  python3 -m json.tool "$snapshot/topology.json" &&
  printf 'Файл для кейса №3 — %s/topology.json\n' "$snapshot"
```

Сверьте `schema_version` со значением `1.0`, адреса, родительские ВМ
и критичность. В массиве `links` должна быть запись
`from_service_id=vm-a.web-check`, `to_service_id=vm-b.echo`,
`protocol=tcp`, `port=8082`. Другие опубликованные объекты допустимы.
Передайте команде №3 полученный `topology.json` для профилей
`hosts`, `services` и `criticality`. Секреты и файл окружения передавать не нужно.
