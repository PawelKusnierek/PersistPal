import { buildBudget, changeRank, indexTrees, prerequisites, rank, restorePlan, treeBudget } from "./skill-planner-progression.js";
import { createBuildLibrary, decodeBuild, parseTreeHash, treeHash } from "./skill-planner-builds.js";
import { effectLink, effectMentions } from "./effect-links.js";

const planner = document.querySelector(".skill-planner");
const chooser = planner.querySelector(".skill-chooser");
const view = planner.querySelector(".skill-tree");
const board = view.querySelector(".skill-tree__board");
const title = view.querySelector("#skill-tree-title");
const inspector = view.querySelector(".skill-inspector");
const hoverTooltip = document.querySelector("#skill-hover-tooltip");
const summary = planner.querySelector(".skill-summary");
const controls = planner.querySelector(".skill-builds");
const status = planner.querySelector(".skill-planner__status");
const assetRoot = planner.dataset.artRoot;
const chooserCards = new Map([...chooser.querySelectorAll("[data-tree]")].map(card => [card.dataset.tree, card]));

let trees, art, rules, tooltips, tree, selected, buildLibrary;
let effectUrl, effectKeywords, appendEffectMentions;
let hoveredNode, focusedNode, tooltipAnchor;
let plan = {};
let routeRequest = 0;
const nodeButtons = new Map();
const gateMarkers = new Map();
const pathSteps = new Map();

function element(tag, className = "", text = "") {
    const node = document.createElement(tag);
    if (className) node.className = className;
    if (text) node.textContent = text;
    return node;
}

function sprite(atlas, filename, id, className) {
    const image = element("span", className);
    const rect = atlas?.sprites[id];
    image.setAttribute("aria-hidden", "true");
    if (!rect) return image;
    const [x, y, width, height] = rect;
    const [atlasWidth, atlasHeight] = atlas.size;
    image.style.backgroundImage = `url("${assetRoot}${filename}")`;
    image.style.backgroundSize = `${100 * atlasWidth / width}% ${100 * atlasHeight / height}%`;
    image.style.backgroundPosition = `${x ? 100 * x / (atlasWidth - width) : 0}% ${y ? 100 * y / (atlasHeight - height) : 0}%`;
    return image;
}

function skillNode(id) {
    const skill = tree.nodes.get(id);
    const button = element("button", `skill-node skill-node--${skill.kind}`);
    button.type = "button";
    button.dataset.skill = id;
    button.setAttribute("aria-keyshortcuts", "Delete");
    const picture = sprite(art.trees[tree.id], `${tree.id}.webp`, skill.parent?.id ?? id, "skill-node__art");
    button.append(picture);
    if (skill.parent) {
        const overlay = skill.kind === "specialization" ? id : skill.kind;
        button.append(sprite(art.overlays, "overlays.webp", overlay, "skill-node__overlay"));
    }
    if (skill.kind === "ultimate") button.append(element("span", "skill-node__name", skill.name));
    const rankLabel = element("span", "skill-node__rank");
    rankLabel.setAttribute("aria-hidden", "true");
    button.append(rankLabel);
    nodeButtons.set(id, { button, rankLabel });
    return button;
}

function step(threshold, content) {
    const row = element("div", "skill-tree__step");
    const marker = element("span", "skill-tree__milestone", String(threshold));
    row.append(marker, content);
    pathSteps.set(row, threshold);
    return row;
}

function gateRow(gates) {
    const row = element("div", "skill-tree__gates");
    for (const gate of gates) {
        const marker = element("span", "skill-tree__gate");
        marker.append(sprite(art.overlays, "overlays.webp", `gate-${gate.fromCap}`, "skill-tree__badge-icon"));
        gateMarkers.set(gate, marker);
        row.append(marker);
    }
    return row;
}

function drawTree() {
    nodeButtons.clear();
    gateMarkers.clear();
    pathSteps.clear();
    title.textContent = tree.name;
    view.className = `skill-tree skill-category--${tree.category.id}`;
    view.querySelector(".skill-tree__icon").replaceChildren(
        sprite(art.chooser, "chooser.webp", tree.id, "skill-tree__title-sprite")
    );

    const passives = element("section", "skill-tree__passives");
    passives.append(element("h2", "", "Passives"));
    const passiveNodes = element("div", "skill-tree__passive-nodes");
    passiveNodes.append(...tree.passives.map(skill => skillNode(skill.id)));
    passives.append(passiveNodes);
    const path = element("div", "skill-tree__path");
    let remainingGates = [...rules.tree.badgeGates];
    for (const skill of tree.actives) {
        const gates = remainingGates.filter(gate => gate.fromCap <= skill.requiredTreePoints);
        if (gates.length) path.append(gateRow(gates));
        remainingGates = remainingGates.slice(gates.length);
        const row = element("div", "skill-tree__active-row");
        row.append(skillNode(skill.id));
        const enhancers = element("div", "skill-tree__enhancers");
        enhancers.append(...skill.enhancers.map(node => skillNode(node.id)));
        const specializations = element("div", "skill-tree__specializations");
        specializations.append(...skill.specializations.map(node => skillNode(node.id)));
        row.append(enhancers, specializations);
        path.append(step(skill.requiredTreePoints, row));
    }
    path.append(gateRow(remainingGates));
    path.append(step(tree.ultimate.requiredTreePoints, skillNode(tree.ultimate.id)));
    board.replaceChildren(passives, path);
    updateTree();
}

function updateTree(message = "") {
    const ranks = plan[tree.id] ?? {};
    const budget = treeBudget(ranks, rules);
    view.querySelector("[data-tree-spent]").textContent = budget.points;
    view.querySelector("[data-tree-cap]").textContent = budget.cap;
    view.querySelector(".skill-tree__progress span").style.width = `${100 * budget.level / budget.cap}%`;
    for (const [id, { button, rankLabel }] of nodeButtons) {
        const skill = tree.nodes.get(id);
        const value = rank(ranks, id);
        const error = prerequisites(tree, skill, ranks, rules);
        rankLabel.textContent = `${value}/${skill.maxRank}`;
        button.dataset.locked = String(Boolean(error));
        button.dataset.owned = String(value > 0);
        button.dataset.selected = String(id === selected?.id);
        button.setAttribute("aria-label", `${skill.parent ? `${skill.parent.name}, ` : ""}${skill.name}, rank ${value} of ${skill.maxRank}${error ? ", locked" : ""}`);
    }
    for (const [row, threshold] of pathSteps) row.dataset.reached = String(budget.points >= threshold);
    for (const [gate, marker] of gateMarkers) {
        const used = budget.cap >= gate.toCap;
        marker.dataset.used = String(used);
        marker.setAttribute("role", "img");
        marker.setAttribute("aria-label", `Level ${gate.fromCap} to ${gate.toCap}: ${gate.badge} Badge ${used ? "spent" : "needed"}`);
        marker.title = marker.getAttribute("aria-label");
        marker.dataset.cap = String(gate.fromCap);
    }
    updateInspector(message);
    updateHoverTooltip();
}

function formatValue(value, unit, table) {
    return `${value.toLocaleString(undefined, { maximumFractionDigits: 2 })}${unit}${table.customHandling ? " (base)" : ""}`;
}

function showStats(skill, ranks) {
    const stats = element("dl", "skill-inspector__stats");
    for (const [label, table, unit] of [
        ["Stamina", skill.staminaCost, ""], ["Cooldown", skill.cooldownSeconds, " s"],
    ]) {
        if (!table) continue;
        const index = Math.min(table.values.length - 1, Math.max(0, rank(ranks, table.rankSource) - table.firstRank));
        const item = element("div");
        item.append(element("dt", "", label), element("dd", "", formatValue(table.values[index], unit, table)));
        stats.append(item);
    }
    return stats;
}

function appendDescriptionParts(line, parts, ranks, linkEffects) {
    for (const part of parts) {
        if (typeof part === "string") {
            if (linkEffects) {
                appendEffectMentions(line, part);
            } else {
                line.append(part);
            }
        } else if (part.keyword) {
            const id = linkEffects && effectKeywords[part.keyword];
            if (id) {
                line.append(effectLink(effectUrl, id, part.keyword));
            } else {
                line.append(element("span", "skill-description__keyword", part.keyword));
            }
        } else if (part.values) {
            const ownedRank = rank(ranks, part.skill);
            const current = ownedRank - part.first;
            if (part.series) {
                part.values.forEach((value, index) => {
                    if (index) line.append(" / ");
                    const item = element("span", "skill-description__value", value);
                    if (index === current) item.classList.add("is-current");
                    line.append(item);
                });
            } else {
                const source = tree.nodes.get(part.skill);
                const displayRank = ownedRank || (source && !source.parent ? 1 : 0);
                const index = Math.max(0, Math.min(displayRank - part.first, part.values.length - 1));
                const value = part.values[index];
                line.append(element("strong", "", value));
            }
        }
    }
}

function armorTable(data, ranks) {
    const table = element("table", "skill-description__armor");
    const index = Math.min(data.rows.length - 1, Math.max(0, rank(ranks, data.skill) - 1));
    const label = `${data.armor} pieces${data.rows.length > 1 ? ` · Skill rank ${index + 1}` : ""}`;
    table.append(element("caption", "", label));
    const headers = table.createTHead().insertRow();
    const values = table.createTBody().insertRow();
    for (const [column, count] of data.pieces.entries()) {
        const header = element("th", "", count.toString());
        header.scope = "col";
        headers.append(header);
        values.insertCell().textContent = data.rows[index][column];
    }
    return table;
}

function description(skill, ranks, linkEffects = false) {
    const body = element("div", "skill-description");
    const tooltip = tooltips[skill.id];
    for (const parts of tooltip?.lines ?? []) {
        const first = parts[0];
        if (first?.include) {
            if (!rank(ranks, first.include)) continue;
            const included = tree.nodes.get(first.include);
            if (included) body.append(description(included, ranks, linkEffects));
        } else if (first?.armor) {
            body.append(armorTable(first, ranks));
        } else if (first?.options) {
            const list = element("ol", "skill-description__options");
            first.options.forEach((option, index) => {
                if (!option.length) return;
                const item = element("li");
                item.value = index + 1;
                if (rank(ranks, first.skill) === index + 1) item.classList.add("is-current");
                appendDescriptionParts(item, option, ranks, linkEffects);
                list.append(item);
            });
            if (list.childElementCount) body.append(list);
        } else {
            const line = element("div", "skill-description__line");
            appendDescriptionParts(line, parts, ranks, linkEffects);
            if (line.textContent.trim()) body.append(line);
        }
    }
    if (!tooltip || tooltip.partial) {
        const note = body.childElementCount ? "Some effect details are unavailable." : "Client effect details are unavailable.";
        body.append(element("div", "skill-description__note", note));
    }
    return body;
}

const skillKinds = {
    passive: "Passive", active: "Active", ultimate: "Ultimate", cooldown: "Cooldown upgrade",
    stamina: "Stamina upgrade", impact: "Impact upgrade", specialization: "Specialization",
};

function positionHoverTooltip() {
    if (!tooltipAnchor?.isConnected) return;
    const tile = tooltipAnchor.getBoundingClientRect();
    const width = document.documentElement.clientWidth;
    const height = document.documentElement.clientHeight;
    const inset = 8;
    hoverTooltip.hidden = tile.bottom < 0 || tile.top > height || tile.right < 0 || tile.left > width;
    if (hoverTooltip.hidden) return;
    const { width: panelWidth, height: panelHeight } = hoverTooltip.getBoundingClientRect();
    let left = tile.right + inset;
    let top = tile.top;
    if (left + panelWidth > width - inset) {
        left = tile.left - panelWidth - inset;
        if (left < inset) {
            left = tile.left + (tile.width - panelWidth) / 2;
            top = tile.bottom + inset;
            if (top + panelHeight > height - inset) top = tile.top - panelHeight - inset;
        }
    }
    hoverTooltip.style.left = `${Math.max(inset, Math.min(left, width - panelWidth - inset))}px`;
    hoverTooltip.style.top = `${Math.max(inset, Math.min(top, height - panelHeight - inset))}px`;
}

function updateHoverTooltip() {
    tooltipAnchor?.removeAttribute("aria-describedby");
    tooltipAnchor = hoveredNode ?? focusedNode;
    if (!tooltipAnchor?.isConnected || !tree) {
        hoverTooltip.hidden = true;
        return;
    }
    const skill = tree.nodes.get(tooltipAnchor.dataset.skill);
    const ranks = plan[tree.id] ?? {};
    const header = element("header", "skill-hover-tooltip__header");
    const heading = element("div");
    heading.append(
        element("div", "skill-hover-tooltip__kind", `${skill.parent?.name ?? tree.name} · ${skillKinds[skill.kind]}`),
        element("div", "skill-hover-tooltip__title", skill.name)
    );
    const artBlock = element("div", "skill-hover-tooltip__art");
    const artId = skill.parent?.id ?? skill.id;
    artBlock.append(sprite(art.trees[tree.id], `${tree.id}.webp`, artId, "skill-hover-tooltip__picture"));
    if (skill.parent) {
        const overlay = skill.kind === "specialization" ? skill.id : skill.kind;
        artBlock.append(sprite(art.overlays, "overlays.webp", overlay, "skill-hover-tooltip__overlay"));
    }
    artBlock.append(element("span", "skill-hover-tooltip__rank", `${rank(ranks, skill.id)}/${skill.maxRank}`));
    header.append(heading, artBlock);
    hoverTooltip.replaceChildren(header);
    const stats = showStats(skill, ranks);
    if (stats.childElementCount) hoverTooltip.append(stats);
    hoverTooltip.append(description(skill, ranks));
    const requirement = prerequisites(tree, skill, ranks, rules);
    if (requirement) hoverTooltip.append(element("div", "skill-hover-tooltip__prerequisite", requirement));
    hoverTooltip.style.setProperty("--tooltip-accent", getComputedStyle(view).getPropertyValue("--accent"));
    hoverTooltip.hidden = false;
    tooltipAnchor.setAttribute("aria-describedby", hoverTooltip.id);
    positionHoverTooltip();
}

function bindSkillTooltips() {
    for (const [enter, leave, isPointer] of [["pointerover", "pointerout", true], ["focusin", "focusout", false]]) {
        board.addEventListener(enter, event => {
            const button = event.target.closest("[data-skill]");
            if (!button || button.contains(event.relatedTarget)) return;
            if (isPointer) {
                if (event.pointerType === "touch") return;
                hoveredNode = button;
            } else {
                if (!button.matches(":focus-visible")) return;
                focusedNode = button;
            }
            updateHoverTooltip();
        });
        board.addEventListener(leave, event => {
            const button = event.target.closest("[data-skill]");
            if (!button || button.contains(event.relatedTarget)) return;
            if (isPointer && hoveredNode === button) hoveredNode = undefined;
            else if (!isPointer && focusedNode === button) focusedNode = undefined;
            else return;
            updateHoverTooltip();
        });
    }
    window.addEventListener("keydown", event => {
        if (event.key !== "Escape" || !tooltipAnchor) return;
        hoveredNode = focusedNode = undefined;
        updateHoverTooltip();
    });
    window.addEventListener("scroll", positionHoverTooltip, { passive: true });
    window.addEventListener("resize", positionHoverTooltip);
}

function updateInspector(message = "") {
    inspector.hidden = !selected;
    if (!selected) return;
    const ranks = plan[tree.id] ?? {};
    inspector.querySelector("h2").textContent = selected.parent ? `${selected.parent.name} · ${selected.name}` : selected.name;
    inspector.querySelector("[data-inspector-rank]").textContent = `Rank ${rank(ranks, selected.id)}/${selected.maxRank}`;
    const requirement = inspector.querySelector("[data-inspector-requirement]");
    requirement.textContent = message || prerequisites(tree, selected, ranks, rules);
    requirement.hidden = !requirement.textContent;

    const details = inspector.querySelector("[data-inspector-details]");
    details.replaceChildren();
    const stats = showStats(selected.parent ?? selected, ranks);
    if (stats.childElementCount) details.append(stats);
    details.append(description(selected, ranks, true));
    if (selected.keywords?.includes("Skill Attack")) {
        details.append(element("p", "skill-description__note", "Skill Attacks use half your Critical Damage bonus."));
    }
    inspector.querySelector("[data-rank-change='1']").disabled =
        !changeRank(plan, tree, selected, 1, rules).plan;
    inspector.querySelector("[data-rank-change='-1']").disabled = !rank(ranks, selected.id);
}

function updateSummary() {
    const budget = buildBudget(plan, rules);
    for (const badge of ["normal", "ultimate"]) {
        summary.querySelector(`[data-${badge}-badges]`).replaceChildren(
            sprite(art.overlays, "overlays.webp", badge, "skill-summary__badge"),
            String(budget[badge])
        );
    }
    summary.querySelector("[data-character-level]").textContent = budget.characterLevel;
    const list = element("ul", "skill-summary__trees");
    const token = buildLibrary.shareToken;
    view.querySelector(".skill-tree__back").href = treeHash(null, token);
    for (const [id, card] of chooserCards) {
        const current = treeBudget(plan[id] ?? {}, rules);
        const cap = element("small", "", `/${current.cap}`);
        card.querySelector(".skill-choice__level").replaceChildren(String(current.points), cap);
        card.querySelector(".skill-choice__track span").style.width = `${100 * current.level / current.cap}%`;
        card.setAttribute("aria-label", `${trees.get(id).name}, ${current.points} of ${current.cap} points spent`);
        card.href = treeHash(id, token);
        if (!current.points) continue;
        const entry = element("li");
        const link = element("a", "", trees.get(id).name);
        link.href = treeHash(id, token);
        entry.append(link, element("span", "", `Level ${current.level}/${current.cap}`));
        list.append(entry);
    }
    summary.querySelector("[data-build-trees]").replaceChildren(list);
    summary.hidden = false;
    buildLibrary.updateBuildLink();
}

function selectRank(skill, delta) {
    selected = skill;
    const result = changeRank(plan, tree, skill, delta, rules);
    if (result.plan) {
        plan = result.plan;
        const shared = buildLibrary.shareToken;
        buildLibrary.updatePlan(plan);
        if (shared) history.replaceState(history.state, "", treeHash(tree.id));
        updateSummary();
    }
    updateTree(result.error);
}

async function navigate(moveFocus = false) {
    const request = ++routeRequest;
    const { id, token } = parseTreeHash(location.hash);
    buildLibrary.resetMessages();
    if (token && token !== buildLibrary.shareToken) {
        try {
            const build = await decodeBuild(token);
            if (request !== routeRequest) return;
            buildLibrary.openShared(build, token);
        } catch {
            if (request !== routeRequest) return;
            history.replaceState(history.state, "", treeHash(id, buildLibrary.shareToken));
            buildLibrary.notify("This build link could not be opened.");
        }
    } else if (!token && buildLibrary.shareToken) {
        buildLibrary.leaveShared();
    }

    const oldTree = tree;
    hoveredNode = focusedNode = undefined;
    updateHoverTooltip();
    tree = trees.get(id);
    plan = buildLibrary.plan;
    selected = undefined;
    chooser.hidden = Boolean(tree);
    view.hidden = !tree;
    if (tree) {
        drawTree();
        if (moveFocus) title.focus({ preventScroll: true });
    } else if (oldTree && moveFocus) {
        chooserCards.get(oldTree.id)?.focus({ preventScroll: true });
    }
    updateSummary();
    if (moveFocus) planner.scrollIntoView({ block: "start" });
}

async function initialize() {
    try {
        const response = await fetch(planner.dataset.catalog);
        if (!response.ok) throw new Error("Missing planner data");
        const catalog = await response.json();
        rules = { ...catalog.progression, pointCostPerRank: catalog.pointCostPerRank };
        trees = indexTrees(catalog.categories);
        art = catalog.art;
        tooltips = catalog.tooltips ?? {};
        effectUrl = catalog.effectUrl;
        effectKeywords = { ...catalog.effectLinks.mentions, ...catalog.effectLinks.keywords };
        appendEffectMentions = effectMentions(effectUrl, catalog.effectLinks.mentions);
        buildLibrary = createBuildLibrary(controls, saved => restorePlan(saved, trees, rules), () => {
            routeRequest += 1;
            plan = buildLibrary.plan;
            selected = undefined;
            history.replaceState(history.state, "", treeHash(tree?.id, buildLibrary.shareToken));
            if (tree) updateTree();
            updateSummary();
        }, () => tree?.id);
        bindSkillTooltips();
        board.addEventListener("click", event => {
            const button = event.target.closest("[data-skill]");
            if (button) selectRank(tree.nodes.get(button.dataset.skill), 1);
        });
        board.addEventListener("contextmenu", event => {
            const button = event.target.closest("[data-skill]");
            if (!button) return;
            event.preventDefault();
            selectRank(tree.nodes.get(button.dataset.skill), -1);
        });
        board.addEventListener("keydown", event => {
            const button = event.target.closest("[data-skill]");
            if (!button || event.key !== "Delete") return;
            event.preventDefault();
            selectRank(tree.nodes.get(button.dataset.skill), -1);
        });
        inspector.addEventListener("click", event => {
            const button = event.target.closest("[data-rank-change]");
            if (button && selected) selectRank(selected, Number(button.dataset.rankChange));
        });
        window.addEventListener("hashchange", () => navigate(true));
        await navigate();
    } catch (error) {
        console.error(error);
        status.textContent = "The Build Planner data could not be loaded. Reload the page to try again.";
        status.hidden = false;
    }
}

initialize();
