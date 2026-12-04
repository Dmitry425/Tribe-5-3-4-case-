import { monitorApi } from "./api.js";

const api = monitorApi();

function renderItem(item, onSelect) {
    const li = document.createElement("li");

    const line = document.createElement("div");
    line.className = "tree-line";
    line.dataset.id = item.id;
    line.textContent = item.name;
    line.addEventListener("click", () => onSelect(item.id));

    li.appendChild(line);

    if (item.children.length > 0) {
        const ul = document.createElement("ul");
        for (const child of item.children) {
            ul.appendChild(renderItem(child, onSelect));
        }
        li.appendChild(ul);
    }

    return li;
}

function renderTree(roots, onSelect) {
    const treeContainer = document.createElement("div");

    for (const root of roots) {
        const rootUl = document.createElement("ul");
        rootUl.className = "tree";
        rootUl.dataset.rootId = root.id;
        rootUl.appendChild(renderItem(root, onSelect));
        treeContainer.appendChild(rootUl);
    }
    return treeContainer;
}

const container = document.getElementById("trees");
let selectedId = null;

function renderCard(id) {
    console.log("renderCard:", id);
}


function onSelect(id) {
    selectedId = id;
    container.querySelectorAll(".tree-line.selected")
        .forEach(el => el.classList.remove("selected"));
    container.querySelector(`.tree-line[data-id="${CSS.escape(id)}"]`)
        ?.classList.add("selected");

    renderCard(id);
}

async function loadTrees() {
    const { items } = await api.objects();
    const treeById = new Map();
    const roots = [];

    for (const item of items) {
        treeById.set(item.id, {
            id: item.id,
            parent_id: item.parent_id,
            kind: item.kind,
            name: item.name,
            source_id: item.source_id,
            children: [],
        })
    }

    for (const item of treeById.values()) {
        if (item.parent_id === null) {
            roots.push(item);
            continue;
        }
        const parent = treeById.get(item.parent_id);
        parent.children.push(item);
    }

    container.replaceChildren(renderTree(roots, onSelect));

    if (selectedId) {
        container
            .querySelector(`.tree-line[data-id="${CSS.escape(selectedId)}"]`)
            ?.classList.add("selected");
    }
}

loadTrees();