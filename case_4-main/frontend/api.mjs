export function monitorApi(base = "http://127.0.0.1:8000") {
  async function read(path, query = {}) {
    const url = new URL("/api/v1/" + path, base);
    url.search = new URLSearchParams(query).toString();
    const response = await fetch(url);
    const data = await response.json();
    if (!response.ok) throw new Error(data.message ?? `HTTP ${response.status}`);
    return data;
  }

  return {
    objects: () => read("objects"),
    latest: (id) => read(`objects/${encodeURIComponent(id)}/latest`),
    async history(id, start, end) {
      const items = [];
      const query = { start, end, limit: "200" };
      do {
        const page = await read(`objects/${encodeURIComponent(id)}/history`, query);
        items.push(...page.items);
        if (!page.next_after) return items;
        query.after = page.next_after;
      } while (true);
    },
  };
}
