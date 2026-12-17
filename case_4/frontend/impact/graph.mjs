// A → B означает, что A обращается к B. Влияние идёт в обратную сторону.
export function dependencies({services, links}) {
  const incoming = new Map(services.map(s => [s.id, new Set()]));
  for (const {from_service_id: a, to_service_id: b} of links) {
    if (incoming.has(a)) incoming.get(b)?.add(a);
  }
  return incoming;
}

export function impact(incoming, root) {
  const queue = incoming.has(root) ? [root] : [];
  const parent = new Map();
  for (let i = 0; i < queue.length; i++) {
    for (const id of incoming.get(queue[i])) {
      if (id === root || parent.has(id)) continue;
      parent.set(id, queue[i]);
      queue.push(id);
    }
  }
  return {
    affected: [...parent.keys()],
    contains: id => parent.has(id),
    via: id => parent.get(id),
    direct: id => parent.get(id) === root,
    path(id) {
      const result = [];
      while (parent.has(id)) {
        result.push(id);
        id = parent.get(id);
      }
      return result.length ? [...result, root] : [];
    }
  };
}

export function matches(service, item) {
  return item?.kind === "container" && item.id === service.id && item.parent_id === service.host_id;
}

const names = ["Веб-сайт", "Шлюз API", "Backend", "PostgreSQL", "Кэш", "Хранилище", "Почта"];
const ids = ["web", "gateway", "backend", "db", "cache", "storage", "mail"];
export const example = {
  hosts: ["Публичная зона", "Приложение", "Данные"].map((name,i) => ({id:"demo-"+i,name})),
  services: ids.map((id,i) => ({id,name:names[i],host_id:"demo-"+[0,0,1,2,2,2,1][i],
    criticality:["high","critical","high","critical","medium","high","low"][i]})),
  links: [[0,1,443],[1,2,8000],[2,3,5432],[2,4,6379],[2,5,9000]].map(([a,b,port]) =>
    ({from_service_id:ids[a],to_service_id:ids[b],protocol:"tcp",port}))
};
