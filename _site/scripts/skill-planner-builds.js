const draftKey = "persistpal.skillPlanner.v1";
const activeKey = "persistpal.skillPlanner.active";
const savedPrefix = "persistpal.skillPlanner.saved.";
const draftId = "draft";
const sharedId = "shared";
const maxNameLength = 80;
const maxBuildBytes = 65536;

function readStorage(key) {
    try {
        return JSON.parse(localStorage.getItem(key));
    } catch {
        return null;
    }
}

function writeStorage(key, value) {
    try {
        localStorage.setItem(key, JSON.stringify(value));
        return true;
    } catch {
        return false;
    }
}

function toBase64(bytes) {
    return btoa(String.fromCharCode(...bytes)).replaceAll("+", "-").replaceAll("/", "_").replace(/=+$/, "");
}

function buildBytes(name, plan) {
    return new TextEncoder().encode(JSON.stringify([name, plan]));
}

async function compressedBuildToken(bytes) {
    if (typeof CompressionStream === "function") {
        try {
            const stream = new Blob([bytes]).stream().pipeThrough(new CompressionStream("deflate"));
            const compressed = new Uint8Array(await new Response(stream).arrayBuffer());
            if (compressed.length < bytes.length) return `1z.${toBase64(compressed)}`;
        } catch {
            // Uncompressed build links use the same schema.
        }
    }
}

export async function encodeBuild(name, plan) {
    const bytes = buildBytes(name, plan);
    return await compressedBuildToken(bytes) ?? `1.${toBase64(bytes)}`;
}

export async function decodeBuild(token) {
    if (token.length > maxBuildBytes * 2 || !/^1z?\.[\w-]+$/.test(token)) {
        throw new Error("Unsupported build link");
    }
    const [format, payload] = token.split(".");
    const bytes = Uint8Array.from(atob(payload.replaceAll("-", "+").replaceAll("_", "/")), char => char.charCodeAt(0));
    const decoder = new TextDecoder("utf-8", { fatal: true });
    let json;
    if (format === "1z") {
        if (typeof DecompressionStream !== "function") throw new Error("Unsupported compression");
        const reader = new Blob([bytes]).stream().pipeThrough(new DecompressionStream("deflate")).getReader();
        let size = 0;
        json = "";
        while (true) {
            const { done, value } = await reader.read();
            if (done) break;
            size += value.byteLength;
            if (size > maxBuildBytes) {
                await reader.cancel();
                throw new Error("Build link is too large");
            }
            json += decoder.decode(value, { stream: true });
        }
        json += decoder.decode();
    } else {
        if (bytes.length > maxBuildBytes) throw new Error("Build link is too large");
        json = decoder.decode(bytes);
    }

    const build = JSON.parse(json);
    if (!Array.isArray(build) || build.length !== 2 || typeof build[0] !== "string"
        || !build[1] || typeof build[1] !== "object" || Array.isArray(build[1])) {
        throw new Error("Invalid build link");
    }
    return { name: build[0].trim().slice(0, maxNameLength) || "Shared build", plan: build[1] };
}

export function treeHash(treeId, token = "") {
    return `#${treeId || "trees"}${token ? `?build=${token}` : ""}`;
}

export function parseTreeHash(hash) {
    const [id, query] = hash.slice(1).split("?", 2);
    return { id, token: new URLSearchParams(query).get("build") || "" };
}

export function createBuildLibrary(controls, normalize, onSwitch, treeId) {
    const dropdown = controls.querySelector("[data-saved-builds]");
    const form = controls.querySelector(".skill-builds__form");
    const nameField = form.querySelector("[name='build-name']");
    const submit = form.querySelector("[type='submit']");
    const nameButtons = {
        new: controls.querySelector("[data-new-build]"),
        copy: controls.querySelector("[data-save-build]"),
        rename: controls.querySelector("[data-rename-build]"),
    };
    const deleteButton = controls.querySelector("[data-delete-build]");
    const deletePanel = controls.querySelector(".skill-builds__delete");
    const confirmDelete = deletePanel.querySelector("[data-confirm-delete]");
    const cancelDelete = deletePanel.querySelector("[data-cancel-delete]");
    const linkField = controls.querySelector(".skill-builds__link input");
    const status = controls.querySelector("[data-build-status]");
    const saved = new Map();
    const stored = new Set();
    let draft = normalize(readStorage(draftKey));
    let localId = draftId;
    let activeId = draftId;
    let editMode;
    let shared;
    let linkUpdate = 0;
    const copiedMessage = "Build link copied.";
    const manualCopyMessage = "Copy the build link from the field.";

    try {
        for (const key of Object.keys(localStorage)) {
            if (!key.startsWith(savedPrefix)) continue;
            const entry = readStorage(key);
            if (typeof entry?.name === "string" && entry.name.trim()) {
                const id = key.slice(savedPrefix.length);
                saved.set(id, { name: entry.name, plan: normalize(entry.plan) });
                stored.add(id);
            }
        }
        const previous = readStorage(activeKey);
        if (saved.has(previous)) localId = activeId = previous;
    } catch {
        // The build library remains usable for the current page with storage disabled.
    }

    function current() {
        if (activeId === sharedId) return shared;
        if (activeId === draftId) return { name: "Draft", plan: draft };
        return saved.get(activeId);
    }

    function renderOptions() {
        const options = [new Option("Draft", draftId)];
        for (const [id, build] of [...saved].sort((a, b) => a[1].name.localeCompare(b[1].name))) {
            options.push(new Option(build.name, id));
        }
        if (shared) options.push(new Option(`Shared · ${shared.name}`, sharedId));
        dropdown.replaceChildren(...options);
        dropdown.value = activeId;
        nameButtons.rename.disabled = deleteButton.disabled = !saved.has(activeId);
    }

    function notify(message) {
        status.textContent = message;
        status.hidden = !message;
    }

    function updateBuildLink() {
        const request = ++linkUpdate;
        const { name, plan } = current();
        const bytes = buildBytes(activeId === draftId ? "Shared build" : name, plan);
        const url = new URL(location.href);
        const tree = treeId();

        function setLink(token) {
            url.hash = treeHash(tree, token);
            linkField.value = url.href;
            if (document.activeElement === linkField) linkField.select();
        }

        if ([copiedMessage, manualCopyMessage].includes(status.textContent)) notify("");
        setLink(`1.${toBase64(bytes)}`);
        controls.hidden = false;
        compressedBuildToken(bytes).then(token => {
            if (token && request === linkUpdate) setLink(token);
        });
    }

    function closeEditors() {
        form.hidden = true;
        deletePanel.hidden = true;
    }

    function persistBuild(id, build) {
        const persisted = writeStorage(savedPrefix + id, build);
        if (persisted) stored.add(id);
        return persisted;
    }

    function select(id) {
        closeEditors();
        activeId = id;
        if (id !== sharedId) {
            localId = id;
            writeStorage(activeKey, id);
        }
        renderOptions();
        onSwitch();
    }

    function showNameForm(mode) {
        closeEditors();
        notify("");
        editMode = mode;
        const copyShared = mode === "copy" && activeId === sharedId;
        nameField.value = mode === "rename" || copyShared ? current().name : "";
        submit.textContent = { new: "Create build", copy: "Save build", rename: "Rename build" }[mode];
        form.hidden = false;
        nameField.focus();
        nameField.select();
    }

    for (const [mode, button] of Object.entries(nameButtons)) {
        button.addEventListener("click", () => showNameForm(mode));
    }
    controls.querySelector("[data-cancel-build]").addEventListener("click", () => {
        form.hidden = true;
        nameButtons[editMode].focus();
    });
    dropdown.addEventListener("change", () => {
        notify("");
        select(dropdown.value);
    });
    form.addEventListener("submit", event => {
        event.preventDefault();
        const name = nameField.value.trim();
        if (!name) {
            notify("Enter a build name.");
            nameField.focus();
            return;
        }
        const rename = editMode === "rename";
        const id = rename ? activeId : crypto.randomUUID();
        if (rename && !saved.has(id)) return;
        const build = { name, plan: editMode === "new" ? {} : current().plan };
        saved.set(id, build);
        const persisted = persistBuild(id, build);
        if (rename) {
            closeEditors();
            renderOptions();
            updateBuildLink();
        } else {
            select(id);
        }
        notify(persisted ? `${rename ? "Renamed build to" : "Saved"} “${name}”.`
            : `“${name}” is available in this tab. Browser storage is unavailable.`);
        dropdown.focus();
    });

    deleteButton.addEventListener("click", () => {
        closeEditors();
        notify("");
        deletePanel.querySelector("[data-delete-message]").textContent = `Delete “${current().name}” from this browser?`;
        deletePanel.hidden = false;
        cancelDelete.focus();
    });
    cancelDelete.addEventListener("click", () => {
        closeEditors();
        deleteButton.focus();
    });
    confirmDelete.addEventListener("click", () => {
        if (deletePanel.hidden || !saved.has(activeId)) return;
        const { name } = current();
        try {
            if (stored.has(activeId)) localStorage.removeItem(savedPrefix + activeId);
        } catch {
            notify("The build could not be deleted from browser storage.");
            return;
        }
        stored.delete(activeId);
        saved.delete(activeId);
        select(draftId);
        notify(`Deleted “${name}”.`);
        dropdown.focus();
    });

    async function copyBuildLink() {
        const request = linkUpdate;
        try {
            await navigator.clipboard.writeText(linkField.value);
            if (request === linkUpdate) notify(copiedMessage);
        } catch {
            if (request !== linkUpdate) return;
            linkField.select();
            notify(manualCopyMessage);
        }
    }

    linkField.addEventListener("click", copyBuildLink);
    linkField.addEventListener("keydown", event => {
        if (event.key !== "Enter") return;
        event.preventDefault();
        copyBuildLink();
    });
    linkField.addEventListener("focus", () => linkField.select());
    renderOptions();

    return {
        get plan() { return current().plan; },
        get shareToken() { return activeId === sharedId ? shared.token : ""; },
        resetMessages() {
            closeEditors();
            notify("");
        },
        openShared(build, token) {
            const plan = normalize(build.plan);
            shared = { name: build.name, plan, token };
            activeId = sharedId;
            renderOptions();
            const changed = Object.entries(build.plan).some(([tree, ranks]) =>
                !ranks || typeof ranks !== "object"
                || Object.entries(ranks).some(([node, count]) => plan[tree]?.[node] !== count));
            notify(changed ? "Opened shared build. Some ranks could not be restored on this game version." : "");
        },
        leaveShared() {
            activeId = localId;
            renderOptions();
        },
        updatePlan(plan) {
            if (activeId === sharedId) {
                shared = { ...shared, plan, token: "" };
                return;
            }
            if (activeId === draftId) {
                draft = plan;
                if (!writeStorage(draftKey, plan)) notify("The draft could not be saved to browser storage.");
                return;
            }
            const build = { ...current(), plan };
            saved.set(activeId, build);
            if (!persistBuild(activeId, build)) notify("Changes could not be saved to browser storage.");
        },
        updateBuildLink,
        notify,
    };
}
