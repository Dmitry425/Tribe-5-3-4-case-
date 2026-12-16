const paths = {
  datacenter: "M3 21h18M5 21V4h10v17M15 9h4v12M8 8h.5m3 0h.5M8 12h.5m3 0h.5M9 21v-5h2v5",
  rack: "M5 2h14v20H5zM5 9h14M5 15h14M8 5.5h2M8 12h2M8 18.5h2",
  server: "M3 3h18v7H3zM3 14h18v7H3zM6 6.5h.5M6 17.5h.5M10 6.5h1M10 17.5h1",
  vm: "M4 3h16q2 0 2 2v10q0 2-2 2H4q-2 0-2-2V5q0-2 2-2ZM8 21h8M12 17v4",
  container: "M12 2 3 7v10l9 5 9-5V7L12 2ZM3 7l9 5 9-5M12 12v10M7.5 4.5l9 5",
  cpu: "M5 5h14v14H5zM9 9h6v6H9zM9 2v3m6-3v3M9 19v3m6-3v3M2 9h3m-3 6h3M19 9h3m-3 6h3",
  ram: "M2 6h20v11H2zM5 17v2m4-2v2m6-2v2m4-2v2M6 10v3m4-3v3m4-3v3m4-3v3",
  external: "M6 18 18 6M7 6h11v11",
  refresh: "M3 10a9 9 0 0 1 15-5l3 3m0-5v5h-5M21 14a9 9 0 0 1-15 5l-3-3m0 5v-5h5",
  sun: "M17 12a5 5 0 1 1-10 0 5 5 0 1 1 10 0M12 2v2m0 16v2M2 12h2m16 0h2M5 5l1.5 1.5m11 11L19 19M5 19l1.5-1.5m11-11L19 5",
  moon: "M20.5 15A9 9 0 0 1 9 3.5 9 9 0 1 0 20.5 15Z",
  bell: "M5 10a7 7 0 1 1 14 0c0 5 2 5 2 7H3c0-2 2-2 2-7M10 21q2 2 4 0M12 2v1",
  close: "M5 5l14 14m0-14L5 19",
  download: "M12 3v12m-5-5 5 5 5-5M4 16v4h16v-4",
  fold: "M6 3l6 6 6-6M6 21l6-6 6 6",
  expand: "M6 9l6-6 6 6M6 15l6 6 6-6",
  search: "M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0M15 15l6 6",
  right: "M9 5l7 7-7 7",
  clock: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M12 7v5l3 2",
  no_data: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M8 12h8",
  high_cpu: "M12 3 2 21h20ZM12 10v4m0 3v.2",
  stopped: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M9 9h6v6H9z",
  ok: "M21 12a9 9 0 1 1-18 0 9 9 0 1 1 18 0M8 12l3 3 5-6",
};

export function icon(name) {
  const ns = "http://www.w3.org/2000/svg";
  const svg = document.createElementNS(ns, "svg");
  svg.setAttribute("viewBox", "0 0 24 24");
  svg.setAttribute("aria-hidden", "true");
  const path = document.createElementNS(ns, "path");
  path.setAttribute("d", paths[name]);
  svg.append(path);
  return svg;
}

for (const node of document.querySelectorAll("[data-icon]")) {
  node.replaceWith(icon(node.dataset.icon));
}
