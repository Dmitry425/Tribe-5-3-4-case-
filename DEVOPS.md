# ZUNAMI. Как запустить оба кейса и проверить стенд

**Если стенд команды уже работает, начни с шага 1.** Сайт можно запустить без пересоздания контейнеров, токенов, таблиц и томов. Если обе ВМ пустые, сначала выполни [установку с нуля](#fresh), потом вернись к шагу 1.

| Где выполнять | Что здесь запущено | Адрес в примере |
|---|---|---|
| **A** — первая Ubuntu, Bash | PostgreSQL, API №4, web-check, агент A, общий сайт и при необходимости Telegram | `10.77.0.10` |
| **B** — вторая Ubuntu, Bash | echo и агент B | `10.77.0.20` |
| **ПК** — ноутбук для показа, PowerShell | SSH и браузер | `127.0.0.1:15500` через туннель к порту 5500 на A |

На ВМ команды выполняй от пользователя `devops`. Для каждого блока указано, куда его вставить. Копируй блок целиком. Если команда завершилась ошибкой, сначала найди её в [таблице в конце](#help).

**Быстрые ссылки** — [запуск сайта](#site) · [агенты](#agents) · [публикация сети](#publish) · [живые графики](#live) · [Telegram](#telegram) · [чек-лист](#done).

## Что подготовить

- Две Ubuntu в одной закрытой сети. На стенде команды у каждой 2 vCPU и 4 ГБ памяти. Нужны SSH, пользователь `devops` с домашней папкой `/home/devops`, доступ к sudo и локальному Docker. Часы обеих ВМ и ПК должны быть синхронизированы.
- Git, curl, Docker Engine с `docker compose` v2 и поддержкой `--wait`, Python 3.13 с `venv`. Для установки нужны доступ к GitHub, PyPI и реестру Docker или локальные копии пакетов и образов.
- С B должен быть доступен TCP 8000 на A, с A — TCP 8082 на B, с ПК — SSH на A. Сайт покажем через SSH. Порты PostgreSQL и Docker открывать не нужно.
- Для действующего стенда нужны прежние `~/.config/zunami/backend.env` на A, файлы агентов и их очереди. Для нового стенда ниже есть генератор секретов. Для Telegram дополнительно нужны токен от BotFather, ID тестового чата и доступ с A к Telegram по HTTPS.
- Для сайта достаточно Python. Nginx и Node.js не требуются. `psutil` устанавливается вместе с агентом. Java для показа схемы в браузере не нужна.

**На ПК** открой два окна PowerShell. В первом выполни `ssh devops@10.77.0.10` для входа на A, во втором — `ssh devops@10.77.0.20` для B. Если к B есть доступ только через A, используй `ssh -J devops@10.77.0.10 devops@10.77.0.20`. Можно работать и через консоли ВМ в Hyper-V.

**На каждой ВМ** проверь адрес и инструменты. Если адреса отличаются, замени их во всех блоках, включая SSH и файлы окружения. Используй IP частных интерфейсов, а не адреса Docker.

~~~bash
whoami
ip -br -4 addr
date -u
git --version
curl --version | head -1
python3 --version
python3 -m venv --help >/dev/null && echo "venv OK"
docker compose version
docker ps --format 'table {{.Names}}\t{{.Status}}\t{{.Ports}}'
systemctl list-units --all 'agent*.service' --no-pager
~~~

Если интерпретатор называется `python3.13`, используй это имя вместо `python3` для создания окружений. Если Docker уже работает, переустанавливать его не нужно.

## 1. Скачать код

**A** — всегда. **B** — для первой установки или обслуживания её контейнера и агента.

~~~bash
git clone --branch main https://github.com/AnaLifta/case_4.git "$HOME/ZUNAMI"
cd "$HOME/ZUNAMI"
git log -1 --oneline
ls run.py case_3/requirements.txt case_4/infra/vm-a/compose.backend.yaml
~~~

Если папка уже существует, не клонируй туда повторно. Проверь `cd ~/ZUNAMI`, `git status -sb` и `git remote -v`. Для чистой ветки `main` этого репозитория выполни `git pull --ff-only origin main`. При чужих изменениях возьми свежую копию в другую папку и поправь пути ниже. Не удаляй старую копию.

**Запомни две папки**. Общий `run.py` лежит в `~/ZUNAMI`. Compose, агент и команды backend лежат в `~/ZUNAMI/case_4`. Команды ниже сами выбирают нужную папку.

## 2. Проверить, что уже работает

**A** — выполни этот блок. Повтори его после нового входа по SSH, если понадобится команда `dc`. Это сокращение для Compose с правильным файлом окружения.

~~~bash
cd "$HOME/ZUNAMI/case_4"
API=http://10.77.0.10:8000
dc() {
  docker compose --env-file "$HOME/.config/zunami/backend.env" \
    -f "$HOME/ZUNAMI/case_4/infra/vm-a/compose.backend.yaml" "$@"
}
dc ps -a
curl --max-time 5 -fsS "$API/readyz"
echo
curl --max-time 5 -fsS http://10.77.0.20:8082/
curl -fsS "$API/api/v1/objects" | python3 -m json.tool
~~~

**Ожидается** `postgres` и `api` в состоянии `healthy`, `web-check` запущен, ответы `{"status":"ok"}` и `vm-b-ok`. В каталоге найди `vm-a`, `vm-b`, `vm-a.web-check` и `vm-b.echo`. Число остальных объектов может отличаться.

- Если всё на месте, переходи к шагу 3. Предупреждение Compose о существующем worker допустимо. Не добавляй `--remove-orphans`.
- Если контейнеры уже созданы, но остановлены, на B выполни `cd ~/ZUNAMI/case_4 && docker compose -f infra/vm-b/compose.yaml start echo`. На A выполни `dc start postgres`, дождись `healthy` по `dc ps`, затем `dc start api web-check`. Повтори проверки.
- Если есть том с данными, но нет конфигурации, восстанови старый `backend.env` у ответственного. **Не генерируй новые токены для существующей базы.**
- Если API доступен, но нет контейнеров в каталоге, проверь [агентов](#agents). Если нет только топологии, используй [шаг 5](#publish).

<a id="site"></a>
## 3. Запустить общий сайт

**A**, отдельное окно SSH. Один раз установи зависимости сайта.

~~~bash
cd "$HOME/ZUNAMI"
python3 -m venv .venv
.venv/bin/python -m pip install -r case_3/requirements.txt
.venv/bin/python -m pip check
~~~

Теперь запусти сайт. При повторном запуске достаточно этого блока.

~~~bash
cd "$HOME/ZUNAMI"
export MONITOR_API=http://10.77.0.10:8000
export WEB_HOST=127.0.0.1
export WEB_PORT=5500
.venv/bin/python run.py
~~~

Дождись `Uvicorn running on http://127.0.0.1:5500`. **Окно оставь открытым.** Сайт и генератор №3 работают вместе. API №4 уже запущен в Docker. Порт 5501 не нужен. Если сайт уже запущен на 5500, проверь его по шагу 4, второй экземпляр не запускай.

**ПК**, отдельное окно PowerShell. Если на ноутбуке уже занят порт 5500, используй показанный ниже порт 15500. Это позволит отличить стенд от локальной копии.

~~~powershell
ssh -N -o ExitOnForwardFailure=yes -L 127.0.0.1:15500:127.0.0.1:5500 devops@10.77.0.10
~~~

После входа окно может выглядеть пустым. Это нормально. Оставь его открытым. В браузере открой **[http://127.0.0.1:15500/](http://127.0.0.1:15500/)**. Все браузерные ссылки ниже рассчитаны на этот туннель. Для браузера на самой A используй 5500.

## 4. Убедиться, что идут настоящие замеры

**A**, в окне с командой `dc`, а не там, где запущен сайт.

~~~bash
curl -fsS http://127.0.0.1:5500/readyz
echo
for id in vm-a vm-a.web-check vm-b vm-b.echo; do
  echo "----- $id -----"
  curl -fsS "http://127.0.0.1:5500/api/v1/objects/$id/latest" | python3 -m json.tool
done
~~~

У работающих ВМ и контейнеров проверь `sample.observed_at`, `cpu_pct` и `memory_used_bytes`. Ноль допустим. `sample: null` означает, что измерений ещё нет. При `no_data` с непустым замером проверь его возраст. Зелёная надпись «Сервер доступен» проверяет API, сама по себе она не подтверждает сбор метрик.

**ПК** — выбери ВМ в дереве, затем контейнер. При интервале `1800` секунд поставь «6 часов» или «24 часа». Один замер даст точку. Для линии нужны хотя бы два числовых замера. Страница опрашивает API каждые 5 секунд, агент работает по своему интервалу. Для быстрой живой демонстрации см. [проверку с интервалом 10 с](#live).

<a id="publish"></a>
## 5. Проверить или опубликовать топологию

**A**. Сначала только чтение.

~~~bash
curl -fsS http://127.0.0.1:5500/api/v1/integrations/netdoc/topology | python3 -m json.tool
~~~

Нужны версия `1.0`, хосты `vm-a` и `vm-b`, сервисы `vm-a.web-check` и `vm-b.echo`, связь от первого ко второму по `tcp` на порту `8082`. Если всё верно, **пропусти запись** и иди к шагу 6.

**Только если топология ещё не опубликована.** Убедись, что оба контейнера присутствуют в каталоге и `dc logs --tail=5 web-check` показывает `vm-b-ok`. Уточни критичность сервисов у команды. Вводи одно из значений `low`, `medium`, `high`, `critical`. Следующая команда записывает подтверждённую связь в базу. Файл из текущего репозитория подключается к разовому контейнеру для чтения, поэтому команда работает и со старым образом без скрипта публикации при наличии миграций `netdoc_*`.

~~~bash
cd "$HOME/ZUNAMI/case_4"
read -r -p "Критичность web-check: " WEB_LEVEL
read -r -p "Критичность echo: " ECHO_LEVEL
test -r backend/publish_topology.py &&
  dc run --rm --no-deps \
    -v "$PWD/backend/publish_topology.py:/srv/zunami/backend/publish_topology.py:ro" \
    api python -m backend.publish_topology \
    --vm-a-ip 10.77.0.10 --vm-b-ip 10.77.0.20 \
    --web-check-criticality "$WEB_LEVEL" --echo-criticality "$ECHO_LEVEL"
~~~

Повтори первый запрос этого шага. При конфликте адресов или критичности сверь значения с командой по [инструкции публикации](case_4/docs/publish-topology.md). Не добавляй `--update` для обхода ошибки.

## 6. Протестировать кейсы вместе

**ПК**. В мониторинге нажми «Экспорт топологии» и проверь скачивание `topology.json`. Затем нажми «Сетевая топология». В новой вкладке дождись «Ваши данные» и одного файла `topology.json`. «Демо-данные» означают встроенный пример, такая проверка ещё не пройдена. Найди `web-check → echo`, выбери профиль и нажми «Сгенерировать схему». Проверь экспорт PNG и PlantUML, историю загрузок и возврат в «Мониторинг».

**A**. Этот блок отправляет в генератор только снимок из API и проверяет все три профиля. Запусти его с уже работающим сайтом.

~~~bash
(
  set -e
  base=http://127.0.0.1:5500
  tmp=$(mktemp -d)
  cd "$tmp"
  curl -fsS "$base/api/v1/integrations/netdoc/topology" -o topology.json
  for profile in hosts services criticality; do
    curl -fsS -F "file=@topology.json;type=application/json" \
      -F "profile=$profile" "$base/api/generate" -o "$profile.json"
    python3 - "$profile.json" "$profile" <<'PY'
import json
import sys
from pathlib import Path

data = json.loads(Path(sys.argv[1]).read_text(encoding="utf-8"))
if data.get("status") != "success" or data.get("profile") != sys.argv[2]:
    raise SystemExit("Ошибка генерации")
if "@startuml" not in data.get("puml", ""):
    raise SystemExit("Нет схемы PlantUML")
print(sys.argv[2], "OK")
PY
  done
  echo "Файлы проверки находятся в $tmp"
)
~~~

Успех — три строки `hosts OK`, `services OK` и `criticality OK`. Если проверена действующая установка, далее нужны только [дополнительные проверки](#live) и [чек-лист](#done). Раздел установки с нуля пропусти.

---

<a id="fresh"></a>
## Установка с нуля на двух подготовленных ВМ

**Только для пустого стенда.** Если на A уже есть том `zunami-postgres-data`, файл `backend.env` или службы агентов, вернись к шагу 2. Не выполняй `docker compose down -v`, очистку томов и удаление очередей.

### А. Инструменты и код на обеих ВМ

Проверь список в начале файла. Для Ubuntu с Python 3.13 в системных пакетах при отсутствии базовых инструментов можно выполнить следующие команды.

~~~bash
sudo apt-get update
sudo apt-get install -y git curl openssh-client python3 python3-venv
python3 --version
~~~

Если Docker отсутствует и в репозитории Ubuntu доступны оба пакета ниже, установи их. При уже установленном Docker Engine из другого источника пропусти установку и проверь `docker compose version`.

~~~bash
sudo apt-get install -y docker.io docker-compose-v2
sudo systemctl enable --now docker
~~~

Проверь `docker ps` от имени `devops`. Для нового стенда администратор может выдать этому доверенному пользователю доступ командой `sudo usermod -aG docker devops`. Доступ к Docker даёт права уровня root. Выйди из SSH и зайди снова. Не меняй права сокета на 777.

Выполни **шаг 1 на A и B**. Далее соблюдай порядок — сначала B, потом A, потом агенты.

### Б. На B поднять echo

~~~bash
cd "$HOME/ZUNAMI/case_4"
export BIND_IP=10.77.0.20
docker compose -f infra/vm-b/compose.yaml up -d
curl -fsS --retry 5 --retry-connrefused http://10.77.0.20:8082/
~~~

Повтори последнюю команду с A. На обеих машинах нужен ответ `vm-b-ok`.

### В. На A подготовить секреты

Проверь `docker volume ls`. Дальше только для новой базы. Скрипт создаёт файл за пределами Git, генерирует независимые секреты и отказывается перезаписывать существующий файл. При других IP замени их внутри блока.

~~~bash
umask 077
mkdir -p "$HOME/.config/zunami"
python3 - <<'PY'
from pathlib import Path
import secrets

path = Path.home() / ".config/zunami/backend.env"
values = {
    "DB_HOST": "postgres", "DB_PORT": "5432",
    "DB_NAME": "zunami_dev", "DB_USER": "postgres",
    "BIND_IP": "10.77.0.10", "VM_B_IP": "10.77.0.20",
    "CORS_ORIGINS": "",
}
for key in ("DB_PASSWORD", "AGENT_A_TOKEN", "AGENT_B_TOKEN",
            "AGENT_SIM_TOKEN", "WORKER_TOKEN", "OPERATOR_TOKEN"):
    values[key] = secrets.token_hex(32)
with path.open("x", encoding="utf-8") as file:
    for key, value in values.items():
        print(key, value, sep="=", file=file)
print("Создан", path)
PY
~~~

Сохрани резервную копию файла в закрытом хранилище команды. Не отправляй его в чат и не прикладывай к отчёту. Для проверки Compose используй `config --quiet`, чтобы не выводить секреты.

### Г. На A запустить PostgreSQL, миграции и API

~~~bash
cd "$HOME/ZUNAMI/case_4"
dc() {
  docker compose --env-file "$HOME/.config/zunami/backend.env" \
    -f "$HOME/ZUNAMI/case_4/infra/vm-a/compose.backend.yaml" "$@"
}
(
  set -e
  dc config --quiet
  docker volume create zunami-postgres-data
  dc up -d --wait postgres
  dc build api
  dc run --rm --no-deps api python -m alembic upgrade head
  dc run --rm --no-deps api python -m backend.seed
  dc up -d --wait --wait-timeout 120 api web-check
  dc ps
  curl -fsS http://10.77.0.10:8000/readyz
  echo
  dc logs --tail=5 web-check
)
~~~

На B тоже проверь `curl -fsS http://10.77.0.10:8000/readyz`. Ожидается `{"status":"ok"}`. PostgreSQL запускается внутри Compose. Устанавливать второй PostgreSQL на хост не нужно. Если получишь `unhealthy`, смотри `dc logs --tail=60 api postgres`. Не запускай `infra/vm-a/compose.yaml` для этого стенда, он предназначен для мока.

<a id="agents"></a>
### Д. Установить агентов и получить первые данные

**На существующем стенде** сначала выполни `systemctl list-units --all 'agent*.service'`. Если уже установлены `agent-a.service` и `agent-b.service`, проверь их журналы в конце этого пункта и сохрани прежние пути SQLite. Не запускай второй экземпляр для той же ВМ.

**Новая установка, на обеих ВМ**. Файл службы ожидает пользователя `devops` и пути внутри `/home/devops`.

~~~bash
cd "$HOME/ZUNAMI/case_4"
mkdir -p "$HOME/zunami-agent/agent" "$HOME/.config/zunami"
cp agent/*.py agent/requirements.txt "$HOME/zunami-agent/agent/"
sudo install -m 0644 agent/systemd/agent@.service /etc/systemd/system/agent@.service
sudo systemctl daemon-reload
cd "$HOME/zunami-agent"
python3 -m venv .venv
.venv/bin/python -m pip install -r agent/requirements.txt
.venv/bin/python -c 'import docker, psutil, requests; print("Зависимости агента OK")'
docker ps
~~~

**Только на A**. Подготовь два отдельных файла. Каждый агент получит только свой токен. Команда рассчитана на формат `backend.env` из шага В. Для уже работающего стенда с другими путями и секретами пропусти этот блок.

~~~bash
umask 077
python3 - <<'PY'
from pathlib import Path

directory = Path.home() / ".config/zunami"
lines = (directory / "backend.env").read_text(encoding="utf-8").splitlines()
env = dict(line.split("=", 1) for line in lines if "=" in line)
for letter in ("a", "b"):
    path = directory / f"agent-{letter}-service.env"
    token = env[f"AGENT_{letter.upper()}_TOKEN"]
    with path.open("x", encoding="utf-8") as file:
        print(f"API_URL=http://{env['BIND_IP']}:8000", file=file)
        print(f"SOURCE_ID=agent-{letter}", file=file)
        print(f"VM_ID=vm-{letter}", file=file)
        print(f"AGENT_TOKEN={token}", file=file)
        print(f"QUEUE_PATH=/home/devops/.local/state/zunami-agent-{letter}/queue.sqlite3", file=file)
    print("Создан", path)
PY
~~~

**С A на B** передай только `agent-b-service.env`. Убедись, что на B нет старого файла. Если разрешён SSH с A на B, выполни на A следующий блок. При первом подключении сверь отпечаток ключа B с администратором.

~~~bash
ssh devops@10.77.0.20 'test ! -e ~/.config/zunami/agent-b-service.env' &&
  scp -p "$HOME/.config/zunami/agent-b-service.env" devops@10.77.0.20:.config/zunami/
~~~

Если обе ВМ доступны только с ПК, вместо этого используй PowerShell после проверки отсутствия старого файла на B.

~~~powershell
scp -3 -p devops@10.77.0.10:.config/zunami/agent-b-service.env devops@10.77.0.20:.config/zunami/
~~~

**На A** запусти только A.

~~~bash
chmod 600 "$HOME/.config/zunami/agent-a-service.env"
sudo systemctl enable --now agent@a.service
sudo systemctl is-active agent@a.service
sudo journalctl -u agent@a.service -n 25 --no-pager
~~~

**На B** запусти только B.

~~~bash
chmod 600 "$HOME/.config/zunami/agent-b-service.env"
sudo systemctl enable --now agent@b.service
sudo systemctl is-active agent@b.service
sudo journalctl -u agent@b.service -n 25 --no-pager
~~~

На старом стенде подставляй именно установленное имя, например `sudo journalctl -u agent-b.service -n 25 --no-pager`. Через 10–30 секунд повтори чтение журналов. Ищи `Collected`, регистрацию контейнера и `accepted`. Первый замер выполняется сразу после начального опроса настроек. Если очередь заблокирована, читай [диагностику](#help).

**Теперь вернись к шагу 2 и пройди шаги 2–6.** Оба контейнера должны появиться до публикации схемы.

---

<a id="live"></a>
## Дополнительные проверки перед защитой

### Живые графики за минуту

Только на согласованном тестовом стенде. Следующая команда меняет частоту сбора на обеих ВМ через штатный API оператора. Перезапускать агентов не нужно. Если интервал уже подходящий, оставь его как есть.

**A**, в терминале с `dc` из шага 2. Сначала определи функцию и посмотри текущие значения. Она берёт токен внутри контейнера API, на экран он не выводится.

~~~bash
interval() {
  dc exec -T api python - "$@" <<'PY'
import json
import os
import sys
from urllib.request import Request, urlopen

source = sys.argv[1]
url = f"http://127.0.0.1:8000/api/v1/sources/{source}/settings"
headers = {"Authorization": "Bearer " + os.environ["OPERATOR_TOKEN"]}
body = None
method = "GET"
if len(sys.argv) == 3:
    method = "PUT"
    headers["Content-Type"] = "application/json"
    body = json.dumps({"interval_seconds": int(sys.argv[2])}).encode()
with urlopen(Request(url, data=body, headers=headers, method=method), timeout=10) as reply:
    print(source, json.load(reply)["interval_seconds"])
PY
}
interval agent-a
interval agent-b
~~~

**Запиши оба числа отдельно.** Например, у A может быть 1800, а у B уже 10. Установи 10 секунд для демонстрации.

~~~bash
interval agent-a 10
interval agent-b 10
~~~

Подожди 40–60 секунд. На сайте выбери «5 мин». Открой `vm-b` и `vm-b.echo`. Проверь, что меняется время замера и на графиках появились точки. CPU может быть близок к нулю. Проверь объекты A тем же способом.

**Необязательная проверка остановленного контейнера** временно прерывает работу echo. Выполни только на учебной B, когда сервис можно прервать и у агента B уже выставлено 10 секунд. Держи второе окно SSH с командой запуска на случай обрыва связи.

~~~bash
cd "$HOME/ZUNAMI/case_4"
(
  export BIND_IP=10.77.0.20
  docker compose -f infra/vm-b/compose.yaml stop echo || exit 1
  trap 'docker compose -f infra/vm-b/compose.yaml start echo' EXIT
  sleep 35
)
curl -fsS --retry 5 --retry-connrefused http://10.77.0.20:8082/
~~~

Пока идёт пауза, проверь `stopped` и прочерки у `vm-b.echo`. После запуска дождись `vm-b-ok` и нового замера `running`. Если echo не вернулся, запусти на B из `~/ZUNAMI/case_4` команду `docker compose -f infra/vm-b/compose.yaml start echo`.

**После показа на A восстанови записанные значения.** Введи их по очереди. Если потерял SSH-сессию, сначала заново определи `dc` и `interval`.

~~~bash
read -r -p "Исходный интервал A в секундах: " old_a
read -r -p "Исходный интервал B в секундах: " old_b
interval agent-a "$old_a"
interval agent-b "$old_b"
interval agent-a
interval agent-b
~~~

<a id="telegram"></a>
### Telegram, если он входит в показ

На A нужен один процесс бота на токен, постоянный том и доступ к `api.telegram.org` по HTTPS. При первом запуске worker может обработать старые инциденты. Используй согласованный тестовый чат. Открой бота в Telegram и нажми Start.

В существующий `~/.config/zunami/backend.env` через редактор добавь `TELEGRAM_BOT_TOKEN` и `TELEGRAM_CHAT_ID` в формате `ИМЯ=значение`, по одному на строку. Не меняй `WORKER_TOKEN`. Для копий во второй чат предусмотрен `TELEGRAM_DEVOPS_CHAT_ID`. Не дублируй ключи.

~~~bash
cd "$HOME/ZUNAMI/case_4"
chmod 600 "$HOME/.config/zunami/backend.env"
docker volume create zunami-worker-data
tg() {
  docker compose --env-file "$HOME/.config/zunami/backend.env" \
    -f infra/vm-a/compose.backend.yaml -f infra/vm-a/compose.telegram.yaml "$@"
}
tg config --quiet && tg up -d --no-deps --build worker
tg ps
tg logs --tail=30 worker
~~~

Проверь `worker` в состоянии `Up`. Отправь боту `/menu` и выбери «Последний замер». Сравни объект и время с сайтом. Для остановки только бота используй `tg stop worker`.

**Отдельная проверка алертов** записывает восемь синтетических точек `vm-sim.api` в PostgreSQL и может отправить сообщения **во все настроенные чаты**. Только для выделенного тестового стенда с разрешёнными тестовыми получателями. Для реальных графиков этот шаг не нужен. Если тест согласован, выполни на A из `~/ZUNAMI/case_4` в терминале с `tg`.

~~~bash
(
  set +x
  ZUNAMI_SIM_TOKEN="$(tg exec -T api printenv AGENT_SIM_TOKEN)" || exit 1
  test -n "$ZUNAMI_SIM_TOKEN" || exit 1
  export ZUNAMI_SIM_TOKEN
  python3 -m simulator.replay --url http://10.77.0.10:8000
)
tg logs --since=2m worker
~~~

При исходно закрытом инциденте ожидаются два открытия при 91% и 92% и два закрытия при 30% и 18%. Сверь ID объекта в сообщениях. Не пересылай сырые журналы с токенами или ID чатов. Подробнее в [инструкции Telegram](case_4/infra/TELEGRAM.md).

<a id="help"></a>
## Если что-то пошло не так

| Симптом | Что проверить первым |
|---|---|
| `dc: command not found` | Повтори первый блок шага 2 на A. Функции живут только в текущем терминале. |
| `No such file` для Compose или `run.py` | Выполни `pwd`. Сайт запускается из `~/ZUNAMI`, команды инфраструктуры из `~/ZUNAMI/case_4`. |
| `Address already in use` | На A выполни `ss -ltnp \| grep -E ':(5500\|8000) '`. Проверь работающий сервер, не останавливай незнакомый процесс. При конфликте на ПК замени только первое число 15500 в команде SSH и адресе браузера на 15501. |
| Сайт не открывается | На A проверь `curl -fsS http://127.0.0.1:5500/readyz`. Если там работает, проверь окно SSH-туннеля и адрес с портом 15500 на ПК. |
| `502` или «Сервер недоступен» | На A проверь `curl -i http://10.77.0.10:8000/readyz`. Если прямой запрос проходит, перезапусти сайт с верным `MONITOR_API`. Docker публикует API на частном IP A. |
| `503` | Посмотри поле `reason` у `/readyz`, затем `dc ps` и `dc logs --tail=60 postgres api`. На новом стенде проверь, что миграции и seed завершились успешно. |
| `no_data` | Проверь `latest` по шагу 4, время UTC, `systemctl is-active` и `journalctl` нужного агента. У объектов `vm-sim.*` нет постоянного агента. |
| Есть ВМ, но нет контейнера | Проверь `docker ps -a` и `docker ps -a --filter label=io.zunami.object-id` на нужной ВМ. При `Docker unavailable` проверь доступ службы к сокету. |
| `401`, `403` или `Delivery blocked` | Сверь пару `agent-a/vm-a` либо `agent-b/vm-b` и токен именно этого источника. После исправления перезапусти только нужную службу, например на B `sudo systemctl restart agent@b.service`. Не удаляй очередь. |
| Схема пустая или виден пример | Проверь `hosts`, `services` и `links` по шагу 5. Потом открой «Сетевая топология» из мониторинга заново. |
| Telegram молчит | Проверь `tg logs --tail=30 worker`, доступ в сеть, Start, ID чата и отсутствие второго бота с тем же токеном. При `cursor_ahead` проверь соответствие тома worker базе API. |

<a id="done"></a>
## Что отправить команде после проверки

Скопируй список, поставь галочки только за выполненные пункты. Укажи версию через `git rev-parse --short HEAD` и время проверки. Если что-то не прошло, напиши букву ВМ, номер шага и текст ошибки без секретов.

- [ ] A и B доступны. API готов. Echo отвечает `vm-b-ok`.
- [ ] Получены свежие замеры двух ВМ и двух контейнеров. На графике несколько точек.
- [ ] Работают поиск, переключение периодов и обновление страницы с сохранением выбора.
- [ ] Скачивается `topology.json`. На схеме с пометкой «Ваши данные» видна связь `web-check → echo`.
- [ ] Три профиля вернули `OK`. Проверено скачивание схемы.
- [ ] Telegram проверен в тестовом чате или отмечен как пропущенный.
- [ ] После тестов echo работает, исходные интервалы восстановлены. Приложены снимки графиков и схемы без токенов.

**На время показа** оставь открытыми терминалы сайта и SSH-туннеля. После показа Ctrl+C в этих двух окнах остановит сайт и туннель. База, API и службы агентов останутся работать. На действующем стенде не останавливай их без согласования.
