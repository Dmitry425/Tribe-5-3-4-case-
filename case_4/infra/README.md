# Стенд на двух Linux-ВМ

DevOps получает две ВМ с Docker Engine, Compose v2 и приватной связностью. Копия репозитория нужна на обеих. Команды ниже выполняются из его корня в Linux. Подставьте выданные приватные IP вместо адресов примера. Вход на 8000 нужен участникам и агентам, на 8082 — ВМ A. Публичные учебные токены предназначены для изолированного стенда.

**1. На ВМ B поднимите учебный HTTP-контейнер.**

```sh
export BIND_IP=192.0.2.11
docker compose -f infra/vm-b/compose.yaml config --quiet
docker compose -f infra/vm-b/compose.yaml up -d
curl --retry 10 --retry-connrefused --retry-delay 1 -fsS "http://$BIND_IP:8082/"
```

Ожидаемый ответ — `vm-b-ok`.

**2. На ВМ A поднимите мок и контейнер-клиент.**

```sh
export BIND_IP=192.0.2.10
export VM_B_IP=192.0.2.11
docker compose -f infra/vm-a/compose.yaml config --quiet
docker compose -f infra/vm-a/compose.yaml up -d --build
curl --retry 10 --retry-connrefused --retry-delay 1 -fsS "http://$BIND_IP:8000/healthz"
docker compose -f infra/vm-a/compose.yaml logs --tail=8 web-check
```

В логе появится ответ ВМ B. У сервисов метки `io.zunami.object-id`, например `vm-b.echo`. Контейнеры остаются различимы при пересоздании. Для демонстрации остановки владелец стенда выполняет на ВМ B `docker compose -f infra/vm-b/compose.yaml stop echo`, затем `start echo` с тем же префиксом команды. Мок содержит учебные замеры. Реальную остановку в его API покажет подключённый агент после реализации сбора.

**3. С ВМ B проверьте доступ к API ВМ A.** Укажите её адрес в переменной `VM_A_IP`.

```sh
export VM_A_IP=192.0.2.10
curl -fsS "http://$VM_A_IP:8000/api/v1/objects"
curl -fsS -H 'Authorization: Bearer demo-b' "http://$VM_A_IP:8000/api/v1/sources/agent-b/settings"
```

**4. После проверки обеих ВМ запустите Python-сценарий** с любой машины с Python 3.13 в этой сети.

```sh
python -m simulator.replay --url "http://$VM_A_IP:8000"
python -m alerting.preview --url "http://$VM_A_IP:8000"
```

Для страницы фронтенда на другом origin задайте `MOCK_ORIGINS` на ВМ A списком точных origin через запятую и повторите `up -d`. Origin относится к адресу страницы в браузере. Переменные для Compose можно вынести в локальный env-файл и передать через `--env-file`. [Документация Docker](https://docs.docker.com/compose/how-tos/environment-variables/variable-interpolation/)

В основной сборке ВМ A получит FastAPI с PostgreSQL, frontend и alert-worker, ВМ B останется вторым источником. Этапы приёмки агента, Python-симуляции, дополнительных функций и Kubernetes описаны в [плане работ](../docs/progress.md).
