export function diagnose(latest, offline = false) {
  if (offline || !latest) return ["Актуальный статус неизвестен", "Проверьте доступность API и повторите запрос."];
  const {status, sample} = latest;
  if (status === "stopped") return ["Объект остановлен", "Проверьте журнал приложения и код завершения контейнера."];
  if (status === "high_cpu" && sample?.cpu_pct >= 85)
    return ["CPU " + sample.cpu_pct + "% достиг порога 85% или превысил его", "Проверьте загрузку процессов и входящий трафик."];
  if (status === "no_data") {
    if (!sample) return ["Замеров ещё нет", "Проверьте регистрацию объекта и запуск агента."];
    if (sample.cpu_pct == null && sample.memory_used_bytes == null && sample.runtime_state !== "stopped")
      return ["Нет доступных показателей", "Сверьте время точки, сбор метрик и связь с агентом."];
    return ["Нет свежих данных за два интервала", "Проверьте связь с агентом и время последнего замера."];
  }
  if (status === "ok") return ["API сообщает о штатной работе", "При жалобах проверьте историю нагрузки и журналы."];
  return ["Недостаточно данных для объяснения статуса", "Сверьте ответ API и журнал агента."];
}
