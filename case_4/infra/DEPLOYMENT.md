# Развёртывание тестового стенда ZUNAMI (D0, D1, D3)

Исполнитель: DevOps, GitHub @stopwearingglasses (учётная запись публикации). Испытания: 14.12.2026 UTC. Требования: [архитектура](../docs/architecture.md), [план](../docs/progress.md), [API v1](../contracts/v1/README.md).

## D0. Инфраструктура

| Узел | Частный IPv4 | Роль |
| --- | --- | --- |
| Windows/Hyper-V | 10.77.0.1/24 | Хост внутренней сети zunami-private |
| zunami-vm-a | 10.77.0.10/24 | PostgreSQL, API, web-check, agent-a |
| zunami-vm-b | 10.77.0.20/24 | echo, agent-b |

Две Linux-ВМ (Ubuntu Server), по 2 vCPU, 4 ГБ RAM, динамический диск 30 ГБ; пользователь devops. Docker Engine и Docker Compose установлены. У каждой ВМ два адаптера: Default Switch с DHCP для доступа в Интернет и внутренний zunami-private со статическим IPv4. На частном интерфейсе шлюз по умолчанию не задаётся. Для клонированной ВМ проверены уникальность hostname, machine-id, SSH host keys и Docker Engine ID. При развёртывании на другом хосте проверьте реальные имена интерфейсов перед применением Netplan, не копируйте MAC-адреса между ВМ.

Проверки на стенде: SSH, ping между ВМ, доступ к Интернету; независимые идентификаторы ВМ. Адрес API: `http://10.77.0.10:8000`. Частная сеть не обеспечивает доступ с компьютеров других участников; способ совместного доступа согласуется отдельно. Передать фактические адреса и связь владельцу каталога; критичность назначает владелец сервиса, экспорт netdoc заполняет бэкенд.

На A создайте постоянные тома (не удаляйте существующие):

```bash
docker volume create zunami-postgres-data
docker volume create zunami-worker-data
```

Второй том используется при [подключении Telegram после D1](TELEGRAM.md). Проверка: `docker volume ls`.

## D1. Рабочий API

На B, из папки `case_4/`:

```bash
export BIND_IP=10.77.0.20
docker compose -f infra/vm-b/compose.yaml up -d
curl -fsS http://10.77.0.20:8082/
```

На A, из папки `case_4/`, используйте `infra/vm-a/compose.backend.yaml` вместо Compose мока. Если старый мок занимает порт 8000, остановите его после согласования; не удаляйте постоянные тома.

Окружение хранится вне Git в `~/.config/zunami/backend.env`, права 0600. Ниже шаблон для **нового** стенда; значения секретов должны быть заполнены до запуска, все пять токенов разные, непустые, без пробелов. Для уже работающей БД сохраните существующие секреты; повторно их не генерируйте без согласованной ротации. Безопасный генератор для нового секрета: `python3 -c 'import secrets; print(secrets.token_hex(32))'` (не публикуйте вывод). Создавайте файл с `umask 077`, не включайте секреты в коммиты и логи.

```dotenv
DB_HOST=postgres
DB_PORT=5432
DB_NAME=zunami_dev
DB_USER=postgres
DB_PASSWORD=
BIND_IP=10.77.0.10
VM_B_IP=10.77.0.20
AGENT_A_TOKEN=
AGENT_B_TOKEN=
AGENT_SIM_TOKEN=
WORKER_TOKEN=
OPERATOR_TOKEN=
CORS_ORIGINS=
```

```bash
chmod 600 ~/.config/zunami/backend.env
dc() { docker compose --env-file "$HOME/.config/zunami/backend.env" -f infra/vm-a/compose.backend.yaml "$@"; }
dc up -d --wait postgres
dc build api
dc run --rm --no-deps api python -m alembic upgrade head
dc run --rm --no-deps api python -m backend.seed
dc up -d --wait --wait-timeout 120 api web-check
dc ps
curl -fsS http://10.77.0.10:8000/healthz
curl -fsS http://10.77.0.10:8000/readyz
curl -fsS http://10.77.0.20:8082/
dc logs --tail=10 web-check
```

Проверить также readyz с B. PostgreSQL 18 не публикует порт наружу; том монтируется в /var/lib/postgresql. API собирается из backend/Dockerfile. При повторном подключении SSH определите функцию dc заново. Не используйте down -v. Перед остановкой API предупредите команду.

Стабильные идентификаторы: agent-a → vm-a → vm-a.web-check; agent-b → vm-b → vm-b.echo. Оба контейнера помечены io.zunami.object-id. Связь web-check → echo: TCP/8082. На испытании readyz доступен с обеих ВМ; web-check получил vm-b-ok. PostgreSQL и API были healthy. Nginx и worker на этом этапе не требуются; публикация фронтенда через единый origin относится к интеграции.

## D3. Симулятор

На тестовом стенде A, из папки `case_4/` (Python 3, дополнительные библиотеки для replay не нужны):

```bash
(
source ~/.config/zunami/backend.env
export ZUNAMI_SIM_TOKEN="$AGENT_SIM_TOKEN"
python3 -m simulator.replay --url http://10.77.0.10:8000
)
```

Проверить историю через GET /api/v1/objects/vm-sim.api/history за окно запуска. Повторить с --live; в отдельном SSH-сеансе изменить настройки sim токеном оператора:

```bash
(
source ~/.config/zunami/backend.env
curl -fsS -X PUT -H "Authorization: Bearer $OPERATOR_TOKEN" \
  -H "Content-Type: application/json" -d '{"interval_seconds":20}' \
  http://10.77.0.10:8000/api/v1/sources/sim/settings
)
```

В проведённом испытании интервал установлен в 20 до live-запуска и изменён на 10 во время работы; после проверки оставлен исходный интервал sim 10. Не прерывайте уже начатую паузу; новый интервал используется при следующем чтении. Не очищайте историю для повтора.

### Фактический результат, 14.12.2026 UTC

Обычный replay: 8/8 accepted; история 14:22:23.925058Z–14:23:33.925058Z содержит восемь точек, next_after=null, CPU 0/91/96/30/null/null/92/18. Для stopped CPU и память null. Для running память 67108864 байт.

Live-журнал (без секретов):

```text
2026-12-14T14:25:49.629128+00:00 running 0 accepted
2026-12-14T14:26:09.661874+00:00 running 91 accepted
2026-12-14T14:26:29.695015+00:00 running 96 accepted
2026-12-14T14:26:49.727739+00:00 running 30 accepted
2026-12-14T14:27:09.768404+00:00 running None accepted
2026-12-14T14:27:29.800658+00:00 stopped None accepted
2026-12-14T14:27:39.841126+00:00 running 92 accepted
2026-12-14T14:27:49.874073+00:00 running 18 accepted
```

Первые пять промежутков ~20 с, последние два ~10 с, без перезапуска. D3 технические испытания пройдены.

Дополнительная проверка A1: `python3 -m alerting.preview --url http://10.77.0.10:8000` с ZUNAMI_WORKER_TOKEN из WORKER_TOKEN (не выводить значение). Фактический вывод первого прогона:

```text
OPEN vm-sim.api 91.0 2026-12-14T14:22:33.925058Z
RECOVERED vm-sim.api 30.0 2026-12-14T14:22:53.925058Z
OPEN vm-sim.api 92.0 2026-12-14T14:23:23.925058Z
RECOVERED vm-sim.api 18.0 2026-12-14T14:23:33.925058Z
```

Это проверка логики переходов, не проверка доставки Telegram. D2 документируется отдельно в ветке devops-d2. I1 проводится совместно с бэкендом; L1 на отдельной БД ещё не выполнен. Официальное принятие D0–D3 и доступ команды к стенду остаются на согласовании. Инструкция описывает проверенный стенд; повторное развёртывание с чистых ВМ по этому документу отдельно не прогонялось.
