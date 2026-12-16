export function monitorApi(base = "http://127.0.0.1:8000") {
  async function read(path, query = {}, signal) {
    const url = new URL(path, base);
    url.search = new URLSearchParams(query).toString();
    const timeout = AbortSignal.timeout(9000);
    const response = await fetch(url, {
      signal: signal ? AbortSignal.any([signal, timeout]) : timeout,
      cache: "no-store",
      credentials: "omit",
    });
    const data = await response.json();
    if (!response.ok) {
      throw new Error(data.message ?? "Ошибка HTTP " + response.status);
    }
    return data;
  }

  return {
    health: () => read("/healthz"),
    ready: () => read("/readyz"),
    objects: () => read("/api/v1/objects"),
    topology: () => read("/api/v1/integrations/netdoc/topology"),
    async topologyFile() {
      let data;
      try {
        data = await read("/api/v1/integrations/netdoc/topology");
      } catch {
        throw new Error("Не удалось получить топологию. Повторите запрос позже.");
      }
      if (data?.schema_version !== "1.0" || !Array.isArray(data.hosts)
          || !Array.isArray(data.services) || !Array.isArray(data.links)) {
        throw new Error("Сервер вернул неверный формат топологии.");
      }
      if (!data.hosts.length) throw new Error("В топологии пока нет хостов.");
      return new File([JSON.stringify(data, null, 2)], "topology.json", { type: "application/json" });
    },
    latest: (id, signal) => read("/api/v1/objects/" + encodeURIComponent(id) + "/latest", {}, signal),
    async history(id, start, end, signal) {
      const items = [];
      const query = { start, end, limit: "500" };
      const path = "/api/v1/objects/" + encodeURIComponent(id) + "/history";
      do {
        const page = await read(path, query, signal);
        items.push(...page.items);
        if (!page.next_after) return items;
        if (page.next_after === query.after) throw new Error("Повтор страницы истории");
        // Сохраняем микросекунды курсора, которые теряются при преобразовании в Date.
        query.after = page.next_after;
      } while (true);
    },
  };
}
