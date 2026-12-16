"use strict";

const ZunamiModel = (() => {
  const limits = Object.freeze({ bytes: 5 * 1024 * 1024, nodes: 120, files: 8, edges: 500 });
  const severityLabels = { critical: "Критичные", high: "Высокая критичность", medium: "Средняя критичность", low: "Низкая критичность" };
  const csvColumns = {
    "hosts.csv": ["id", "name", "ip"],
    "services.csv": ["id", "name", "host_id", "criticality"],
    "links.csv": ["from_service_id", "to_service_id", "protocol", "port"],
  };
  const networkCsvNames = Object.keys(csvColumns);
  const layouts = {
    host: "По хостам",
    service: "По сервисам",
    severity: "По критичности",
  };
  const starter = {
    nodes: [
      { id: "gateway", name: "API Gateway", host: "edge-01", kind: "Точка входа", severity: "high", active: true },
      { id: "web", name: "Web Client", host: "edge-01", kind: "Интерфейс", severity: "low", active: true },
      { id: "auth", name: "Auth Service", host: "app-01", kind: "Сервисы", severity: "high", active: true },
      { id: "orders", name: "Order Service", host: "app-01", kind: "Сервисы", severity: "medium", active: true },
      { id: "postgres", name: "PostgreSQL", host: "data-01", kind: "Хранилища", severity: "high", active: true },
      { id: "redis", name: "Redis Cache", host: "data-01", kind: "Хранилища", severity: "medium", active: true },
    ],
    edges: [
      { source: "web", target: "gateway" },
      { source: "gateway", target: "auth" },
      { source: "gateway", target: "orders" },
      { source: "auth", target: "postgres" },
      { source: "orders", target: "postgres" },
      { source: "orders", target: "redis" },
    ],
  };
  const example = {
    schema_version: "1.0",
    hosts: [
      { id: "vm-a", name: "VM A", ip: "192.0.2.10" },
      { id: "vm-b", name: "VM B", ip: "192.0.2.11" },
    ],
    services: [
      { id: "vm-a.web-check", name: "Проверка HTTP", host_id: "vm-a", criticality: "medium" },
      { id: "vm-b.echo", name: "Учебный HTTP", host_id: "vm-b", criticality: "high" },
    ],
    links: [{ from_service_id: "vm-a.web-check", to_service_id: "vm-b.echo", protocol: "tcp", port: 8082 }],
  };

  function valueOf(...values) {
    for (const value of values) {
      if (typeof value !== "string" && typeof value !== "number") continue;
      const clean = String(value).trim();
      if (clean) return clean.slice(0, 100);
    }
    return "";
  }

  function severityOf(value) {
    const key = valueOf(value).toLowerCase();
    if (["high", "critical", "критичная", "критический", "высокая", "p0", "критично"].includes(key)) return "high";
    if (["medium", "warning", "средняя", "p1", "средне"].includes(key)) return "medium";
    return "low";
  }

  function activeOf(row) {
    const status = valueOf(row.active, row.status, row.state).toLowerCase();
    return row.active !== false && !["false", "0", "inactive", "offline", "stopped", "down", "неактивен"].includes(status);
  }

  function parseTable(text, separator, columns) {
    const rows = [];
    let row = [];
    let cell = "";
    let quoted = false;
    let closed = false;

    for (let index = 0; index < text.length; index += 1) {
      const character = text[index];
      if (quoted) {
        if (character !== '"') cell += character;
        else if (text[index + 1] === '"') {
          cell += '"';
          index += 1;
        } else {
          closed = true;
          quoted = false;
        }
      } else if (character === separator || character === "\n" || character === "\r") {
        row.push(columns ? cell : cell.trim());
        cell = "";
        closed = false;
        if (character !== separator) {
          if ((columns && row.length > 1) || row.some(Boolean)) rows.push(row);
          row = [];
          if (character === "\r" && text[index + 1] === "\n") index += 1;
        }
      } else if (closed && /\s/.test(character)) {
        continue;
      } else if (character === '"' && !cell.trim() && !closed) {
        cell = "";
        quoted = true;
      } else {
        if (closed || character === '"') throw Error("Проверьте кавычки в таблице.");
        cell += character;
      }
    }
    if (quoted) throw Error("В таблице есть незакрытая кавычка.");
    row.push(columns ? cell : cell.trim());
    if ((columns && row.length > 1) || row.some(Boolean)) rows.push(row);
    const [header, ...records] = rows;
    if (columns) {
      if (!header || columns.some((name) => !header.includes(name))) {
        throw Error("Нужны столбцы: " + columns.join(", ") + ".");
      }
      return records.map((record) => Object.fromEntries(header.map((name, index) => [name, record[index]])));
    }
    if (!header || !records.length) throw Error("В таблице нужны заголовки и хотя бы одна строка.");
    const keys = header.map((name) => name.toLowerCase().replace(/\s+/g, "_"));
    if (!keys.some((name) => ["name", "id", "service", "host", "имя", "сервис", "хост"].includes(name))) {
      throw Error("В таблице нужна колонка name, id, service или host.");
    }
    return records.map((record) => {
      if (record.length !== keys.length) throw Error("Количество ячеек в строках отличается от заголовка.");
      return Object.fromEntries(keys.map((key, index) => [key, record[index]]));
    });
  }

  function collection(value) {
    if (Array.isArray(value)) return value;
    if (!value || typeof value !== "object") return [];
    return Object.entries(value).map(([id, entry]) => {
      if (entry && typeof entry === "object" && !Array.isArray(entry)) return { ...entry, id: entry.id ?? id, name: entry.name ?? id };
      return { id, name: id };
    });
  }

  function dependencies(value) {
    if (Array.isArray(value)) return value.map(valueOfSingle).filter(Boolean);
    if (value && typeof value === "object") return Object.keys(value);
    return valueOf(value).split(/[;|,]/).map((part) => part.trim()).filter(Boolean);
  }

  function valueOfSingle(value) {
    return valueOf(value && typeof value === "object" ? value.id ?? value.name : value);
  }

  function stringField(row, key, path) {
    if (typeof row?.[key] !== "string") throw Error(path + "." + key + ": требуется строка.");
    return row[key];
  }

  function validIp(ip) {
    const [address, scope, extra] = ip.split("%");
    const validIpv4 = (value) => /^(?:0|[1-9][0-9]{0,2})(?:\.(?:0|[1-9][0-9]{0,2})){3}$/.test(value)
      && value.split(".").every((part) => Number(part) <= 255);
    if (!address.includes(":")) return scope === undefined && validIpv4(address);
    if (scope === "" || extra !== undefined || !/^[0-9a-f:.]+$/i.test(address)) return false;
    if (address.includes(".") && !validIpv4(address.split(":").at(-1))) return false;
    try {
      return Boolean(new URL("http://[" + address + "]/").hostname);
    } catch {
      return false;
    }
  }

  function normalizeNetwork(input) {
    const schemaVersion = stringField(input, "schema_version", "Сеть");
    for (const key of ["hosts", "services", "links"]) {
      if (!Array.isArray(input[key])) throw Error(key + ": требуется список.");
    }
    const hosts = input.hosts.map((host, index) => {
      const path = "hosts[" + index + "]";
      const id = stringField(host, "id", path);
      const name = stringField(host, "name", path);
      const ip = stringField(host, "ip", path);
      if (!validIp(ip)) throw Error(path + ".ip: некорректный адрес IPv4 или IPv6.");
      return { id, name, ip };
    });
    const hostsById = new Map(hosts.map((host) => [host.id, host]));
    const reservedIds = new Set(input.services.map((service) => service?.id));
    const servicesById = new Map();
    const nodes = input.services.map((service, index) => {
      const path = "services[" + index + "]";
      const serviceId = stringField(service, "id", path);
      const name = stringField(service, "name", path);
      const hostId = stringField(service, "host_id", path);
      const severity = stringField(service, "criticality", path);
      const host = hostsById.get(hostId);
      if (!host) throw Error(path + ".host_id: хост «" + hostId + "» не существует.");
      if (!Object.hasOwn(severityLabels, severity)) {
        throw Error(path + ".criticality: допустимы low, medium, high и critical.");
      }
      let id = serviceId;
      if (servicesById.has(serviceId)) {
        id += "#" + index;
        while (reservedIds.has(id)) id += "#";
        reservedIds.add(id);
      } else {
        servicesById.set(serviceId, id);
      }
      return { id, serviceId, name, host: host.name, hostId, ip: host.ip, severity, active: true };
    });
    const edges = input.links.map((link, index) => {
      const path = "links[" + index + "]";
      const source = stringField(link, "from_service_id", path);
      const target = stringField(link, "to_service_id", path);
      const protocol = stringField(link, "protocol", path);
      if (!servicesById.has(source)) throw Error(path + ".from_service_id: сервис «" + source + "» не существует.");
      if (!servicesById.has(target)) throw Error(path + ".to_service_id: сервис «" + target + "» не существует.");
      const rawPort = link.port;
      const port = typeof rawPort === "number" || typeof rawPort === "boolean"
        || (typeof rawPort === "string" && /^[+-]?\d+(?:\.0+)?$/.test(rawPort.trim())) ? Number(rawPort) : NaN;
      if (!Number.isInteger(port) || port < 1 || port > 65535) throw Error(path + ".port: нужно целое число от 1 до 65535.");
      return { source, target, protocol, port };
    });
    return { hosts, schemaVersion, nodes, edges, unresolved: 0 };
  }

  function isNetwork(input) {
    return input && (Object.hasOwn(input, "schema_version")
      || (Array.isArray(input.services) && input.services.some((service) => service && Object.hasOwn(service, "host_id")))
      || (Array.isArray(input.links) && input.links.some((link) => link && Object.hasOwn(link, "from_service_id"))));
  }

  function parseNetworkCsv(tables) {
    const input = { schema_version: "1.0" };
    for (const name of networkCsvNames) {
      try {
        input[name.slice(0, -4)] = parseTable(tables.get(name).replace(/^\ufeff/, ""), ",", csvColumns[name]);
      } catch (error) {
        throw Error(name + ": " + error.message);
      }
    }
    return normalizeNetwork(input);
  }

  function normalize(input) {
    const rawNodes = [];
    const rawEdges = [];
    const names = new Map();
    const seen = new Set();

    function addRow(value, hostName) {
      if (value === null || (typeof value !== "object" && typeof value !== "string") || Array.isArray(value)) return;
      const row = typeof value === "string" ? { name: value } : value;
      const explicitHost = valueOf(row.host, row.hostname, row["хост"], hostName);
      const host = explicitHost || "Без хоста";
      const name = valueOf(row.name, row.label, row.service, row["сервис"], row["имя"], row.id, explicitHost);
      if (!name) return;
      const id = valueOf(row.id) || (explicitHost && explicitHost !== name ? explicitHost + ":" + name : name);
      if (!seen.has(id)) {
        rawNodes.push({
          id,
          name,
          host,
          kind: valueOf(row.kind, row.type, row.group, row["тип"]),
          severity: severityOf(row.severity ?? row.criticality ?? row.priority ?? row["критичность"]),
          active: activeOf(row),
        });
        if (rawNodes.length > limits.nodes) throw Error("Файл содержит больше " + limits.nodes + " узлов.");
        seen.add(id);
        const candidates = names.get(name) ?? [];
        candidates.push({ id, host });
        names.set(name, candidates);
      }
      for (const target of dependencies(row.depends_on ?? row.dependencies ?? row.dependsOn ?? row["зависит_от"])) {
        rawEdges.push({ source: id, target });
      }
    }

    const top = input && typeof input === "object" ? input : {};
    if (Array.isArray(top)) for (const row of top) addRow(row);
    for (const row of collection(top.nodes)) addRow(row);
    for (const row of collection(top.services)) addRow(row);
    for (const hostEntry of collection(top.hosts)) {
      const host = typeof hostEntry === "string" ? { name: hostEntry } : hostEntry;
      if (!host || typeof host !== "object") continue;
      const hostName = valueOf(host.name, host.hostname, host.id);
      if (!hostName) continue;
      const services = collection(host.services ?? host.nodes);
      if (!services.length) addRow(host, hostName);
      for (const service of services) addRow(service, hostName);
    }
    if (!rawNodes.length) throw Error("Не найдено ни одного узла. Используйте nodes, services, hosts или таблицу узлов.");
    for (const edge of [...collection(top.edges), ...collection(top.links), ...collection(top.connections)]) {
      if (!edge || typeof edge !== "object") continue;
      rawEdges.push({
        source: valueOfSingle(edge.source ?? edge.from ?? edge[0]),
        target: valueOfSingle(edge.target ?? edge.to ?? edge[1]),
      });
    }
    const byId = new Map(rawNodes.map((node) => [node.id, node]));
    const resolve = (label, host) => {
      if (byId.has(label)) return label;
      const candidates = names.get(label) ?? [];
      return candidates.find((candidate) => candidate.host === host)?.id ?? (candidates.length === 1 ? candidates[0].id : null);
    };
    const edges = new Map();
    let unresolved = 0;
    for (const edge of rawEdges) {
      const source = resolve(edge.source);
      const target = resolve(edge.target, byId.get(source)?.host);
      if (!source || !target || source === target) {
        unresolved += 1;
        continue;
      }
      edges.set(JSON.stringify([source, target]), { source, target });
      if (edges.size > limits.edges) throw Error("Файл содержит больше " + limits.edges + " связей.");
    }
    return { nodes: rawNodes, edges: [...edges.values()], unresolved };
  }

  function parseDocument(text, filename) {
    const content = text.replace(/^\ufeff/, "");
    const extension = filename.split(".").at(-1).toLowerCase();
    if (extension === "json") {
      let data;
      try {
        data = JSON.parse(content);
      } catch {
        throw Error("Некорректный JSON. Проверьте синтаксис файла.");
      }
      return isNetwork(data) ? normalizeNetwork(data) : normalize(data);
    }
    if (extension === "yaml" || extension === "yml") {
      let data;
      try {
        data = globalThis.jsyaml.load(content, { maxAliases: 50, maxDepth: 30 });
      } catch {
        throw Error("Некорректный YAML. Проверьте отступы и синтаксис файла.");
      }
      return isNetwork(data) ? normalizeNetwork(data) : normalize(data);
    }
    if (extension === "csv" || extension === "tsv") {
      const firstLine = content.split(/\r?\n/, 1)[0];
      const separator = extension === "tsv" ? "\t" : /;/.test(firstLine) ? ";" : ",";
      return normalize(parseTable(content, separator));
    }
    throw Error("Формат не поддерживается. Выберите JSON, CSV или YAML (.yaml, .yml).");
  }

  function merge(graphs) {
    if (graphs.length === 1) return graphs[0];
    const nodes = new Map();
    const edges = new Map();
    const hosts = new Map();
    const networkEdges = new Map();
    const hasNetwork = graphs.some((graph) => graph.hosts);
    for (const graph of graphs) {
      for (const node of graph.nodes) nodes.set(node.id, node);
      if (graph.hosts) {
        for (const host of graph.hosts) hosts.set(host.id, host);
        const occurrences = new Map();
        for (const edge of graph.edges) {
          const key = JSON.stringify([edge.source, edge.target, edge.protocol, edge.port]);
          const occurrence = (occurrences.get(key) ?? 0) + 1;
          occurrences.set(key, occurrence);
          networkEdges.set(key + ":" + occurrence, edge);
        }
      } else {
        for (const edge of graph.edges) edges.set(JSON.stringify([edge.source, edge.target]), edge);
      }
    }
    if (!hasNetwork && (nodes.size > limits.nodes || edges.size > limits.edges)) {
      throw Error("Общий предел схемы: " + limits.nodes + " узлов и " + limits.edges + " связей.");
    }
    return {
      nodes: [...nodes.values()], edges: [...edges.values(), ...networkEdges.values()],
      ...(hasNetwork ? { hosts: [...hosts.values()] } : {}),
    };
  }

  function partition(graph, settings) {
    const groups = new Map();
    const nodes = graph.nodes.filter((node) => settings.inactive || node.active);
    const ids = new Set(nodes.map((node) => node.id));
    const edges = settings.connections ? graph.edges.filter((edge) => ids.has(edge.source) && ids.has(edge.target)) : [];
    if (graph.hosts && settings.mode === "host") {
      const byHost = new Map(graph.hosts.map((host) => [host.id, [host.name, [], host.ip]]));
      for (const node of nodes) {
        if (byHost.has(node.hostId)) byHost.get(node.hostId)[1].push(node);
        else {
          if (!groups.has(node.host)) groups.set(node.host, []);
          groups.get(node.host).push(node);
        }
      }
      return { nodes, groups: [...byHost.values(), ...groups], edges };
    }
    if (graph.hosts && settings.mode === "service") {
      return { nodes, groups: nodes.length ? [["Сервисы", nodes]] : [], edges };
    }
    for (const node of nodes) {
      const group = settings.mode === "host" ? node.host
        : settings.mode === "severity" ? nodeSeverityLabel(node)
          : node.kind || node.name;
      if (!groups.has(group)) groups.set(group, []);
      groups.get(group).push(node);
    }
    const entries = [...groups];
    if (settings.mode === "severity") {
      const order = Object.values(severityLabels);
      entries.sort(([a], [b]) => order.indexOf(a) - order.indexOf(b));
    }
    return { nodes, groups: entries, edges };
  }

  function isCritical(node) {
    return node.severity === "critical" || (node.hostId === undefined && node.severity === "high");
  }

  function nodeSeverityLabel(node) {
    return severityLabels[isCritical(node) ? "critical" : node.severity];
  }

  function toPlantUml(graph, settings) {
    const { groups, edges } = partition(graph, settings);
    const aliases = new Map();
    const safeText = (value) => value.replace(/[^\p{L}\p{N}\p{M} .,:()/_-]/gu, " ").trim() || "Узел";
    const lines = ["@startuml", "left to right direction"];
    let nextAlias = 1;
    const contractText = (value) => value.replace(/[^\p{L}\p{N}\p{M} .,:()/_-]/gu,
      (character) => "<U+" + character.codePointAt(0).toString(16).toUpperCase().padStart(4, "0") + ">");
    const text = graph.hosts ? contractText : safeText;
    const groupType = graph.hosts && settings.mode === "host" ? "node" : "package";
    const flat = graph.hosts && settings.mode === "service";
    for (const [index, [group, nodes]] of groups.entries()) {
      if (!flat) {
        const groupAlias = graph.hosts ? " as G" + (index + 1) : "";
        lines.push(groupType + ' "' + text(group) + '"' + groupAlias + " {");
      }
      for (const node of nodes) {
        const alias = "N" + nextAlias++;
        aliases.set(node.id, alias);
        const color = settings.critical && isCritical(node) ? " #FBE2E8" : "";
        const declaration = graph.hosts ? "component" : "rectangle";
        lines.push((flat ? "" : "  ") + declaration + ' "' + text(node.name) + '" as ' + alias + color);
      }
      if (!flat) lines.push("}");
    }
    for (const { source, target, protocol, port } of edges) {
      const label = port === undefined ? "" : " : " + contractText(protocol) + ":" + port;
      lines.push(aliases.get(source) + " --> " + aliases.get(target) + label);
    }
    return [...lines, "@enduml"].join("\n") + "\n";
  }

  return { limits, layouts, starter, example, networkCsvNames, parseDocument, parseNetworkCsv,
    merge, partition, toPlantUml, isCritical, nodeSeverityLabel };
})();
