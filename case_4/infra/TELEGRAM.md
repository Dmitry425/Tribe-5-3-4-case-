# Telegram на VM-A

Используйте код из main с DevOps D1/D2 и файлами бота. Сначала выполните [D0 и D1](DEPLOYMENT.md). Убедитесь, что API готов и с VM-A доступен api.telegram.org по HTTPS. Остановите прежнюю копию бота с тем же токеном.

1. В Telegram откройте бота и нажмите Start. Для группы добавьте бота и разрешите ему писать.
2. На VM-A добавьте в существующий файл ~/.config/zunami/backend.env значения из BotFather и числовой ID чата. Сохраните прежний WORKER_TOKEN. Для второго чата можно добавить TELEGRAM_DEVOPS_CHAT_ID.

~~~dotenv
TELEGRAM_BOT_TOKEN=
TELEGRAM_CHAT_ID=
~~~

3. Из папки `case_4/` в Bash выполните команды ниже. Функция tg действует в текущем терминале.

~~~bash
chmod 600 ~/.config/zunami/backend.env
docker volume create zunami-worker-data
tg() {
  docker compose --env-file "$HOME/.config/zunami/backend.env" \
    -f infra/vm-a/compose.backend.yaml -f infra/vm-a/compose.telegram.yaml "$@"
}
tg config --quiet
tg up -d --build worker
tg logs --tail=30 worker
~~~

4. Отправьте /menu в основной чат и выберите «Последний замер». При первом запуске с пустой SQLite бот прочитает всю ленту, поэтому могут прийти уведомления за прошлые периоды. При CPU от 85% он открывает инцидент, ниже 85% закрывает. Кнопки демо используют искусственные данные.

Для остановки выполните `tg stop worker`. После изменения настроек выполните `tg up -d worker`. Сохраняйте том zunami-worker-data между запусками. При ошибке 401 или 403 проверьте, что API и worker запущены с одним WORKER_TOKEN. При 409 cursor_ahead проверьте, соответствует ли сохранённая SQLite текущей базе API.

Compose подключает worker к http://api:8000 и передаёт WORKER_TOKEN под именем ZUNAMI_WORKER_TOKEN. Для запуска без Telegram используйте исходный Compose из D1. [Подробности работы бота](../alerting/telegram_bot/README.md).

## Проверка на тестовом стенде

В том же терминале выполните `tg ps`. У api должен быть статус healthy, у worker — Up. Проверьте запуск и получение команд через /menu до отправки тестовых данных.

Для проверки всей цепочки на VM-A запустите симулятор один раз из папки `case_4/`. Он добавит восемь замеров vm-sim.api в PostgreSQL и отправит уведомления во все настроенные чаты. Команда берёт токен симулятора из контейнера API, не выводя его на экран.

~~~bash
(
  set +x
  export ZUNAMI_SIM_TOKEN
  ZUNAMI_SIM_TOKEN="$(tg exec -T api printenv AGENT_SIM_TOKEN)" || exit 1
  test -n "$ZUNAMI_SIM_TOKEN" || exit 1
  python3 -m simulator.replay --url http://10.77.0.10:8000
)
tg logs --since=2m worker
~~~

Если IP стенда другой, замените 10.77.0.10 на BIND_IP из backend.env. Ожидайте два открытия (91% и 92%) и два закрытия (30% и 18%) в каждом чате. Значение 96% продолжает первый инцидент. В логах успешной доставки есть message_id. Дождитесь всех четырёх сообщений, выполните `tg restart worker` и проверьте `tg logs --since=1m worker`. Начальный курсор должен быть ненулевым, а уже доставленные сообщения этого прогона не должны прийти повторно.
