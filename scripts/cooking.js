const navigation = document.querySelector(".cooking-navigation");
const form = document.querySelector(".cooking-search");
const search = document.querySelector("#cooking-search");
const recipesPanel = document.querySelector("#recipes");
const buffsPanel = document.querySelector("#food-buffs");
const filterLabel = document.querySelector(".cooking-filter");
const activeBuffName = document.querySelector("#active-food-buff");

const normalize = (text) => text.toLowerCase().replace(/[\s()]+/g, " ").trim();
const recipes = Array.from(recipesPanel.querySelectorAll(".recipe-card"), (card) => ({
    card,
    buffs: card.dataset.buffs.split(" "),
    terms: [
        normalize(`${card.querySelector(".recipe-header").textContent} ${card.querySelector(".recipe-ingredients").textContent}`),
        ...Array.from(card.querySelectorAll("[data-buff-text]"), (buff) => normalize(buff.dataset.buffText)),
    ],
}));
const buffGroups = Array.from(buffsPanel.querySelectorAll(".food-buff-card"), (card) => ({
    card,
    tiers: Array.from(card.querySelectorAll(".food-buff-tier"), (tier) => ({
        element: tier,
        terms: normalize(tier.dataset.buffText),
    })),
}));

const requestedBuff = document.getElementById(new URLSearchParams(location.search).get("buff"));
let selectedBuff;

function showCount(panel, count, label) {
    panel.querySelector("[data-result-count]").textContent = `${count} ${label}`;
    panel.querySelector("[data-empty]").hidden = count > 0;
}

function filterCatalog() {
    const words = normalize(search.value).split(" ").filter(Boolean);
    const matchesSearch = (text) => words.every((word) => text.includes(word));
    const buffIds = selectedBuff ? (selectedBuff.dataset.tiers ?? selectedBuff.id).split(" ") : [];

    let recipeCount = 0;
    for (const recipe of recipes) {
        const matchesBuff = !selectedBuff || recipe.buffs.some((id) => buffIds.includes(id));
        recipe.card.hidden = !matchesBuff || !recipe.terms.some(matchesSearch);
        if (!recipe.card.hidden) recipeCount++;
    }

    let buffCount = 0;
    for (const group of buffGroups) {
        for (const tier of group.tiers) tier.element.hidden = !matchesSearch(tier.terms);
        group.card.hidden = group.tiers.every((tier) => tier.element.hidden);
        if (!group.card.hidden) buffCount++;
    }

    filterLabel.hidden = !selectedBuff;
    activeBuffName.textContent = selectedBuff?.dataset.buffName ?? "";
    showCount(recipesPanel, recipeCount, recipeCount === 1 ? "recipe" : "recipes");
    showCount(buffsPanel, buffCount, buffCount === 1 ? "food buff" : "food buffs");
}

function showLocation() {
    const target = document.getElementById(location.hash.slice(1));
    const panel = target?.closest("[data-cooking-panel]") ?? recipesPanel;
    recipesPanel.hidden = panel !== recipesPanel;
    buffsPanel.hidden = panel !== buffsPanel;
    for (const link of navigation.querySelectorAll("a")) {
        if (link.hash === `#${panel.id}`) link.setAttribute("aria-current", "location");
        else link.removeAttribute("aria-current");
    }

    selectedBuff = panel === recipesPanel && requestedBuff?.dataset.buffName ? requestedBuff : null;
    filterCatalog();
    if (!target || !panel.contains(target)) return;
    if (target === panel) {
        navigation.scrollIntoView({ block: "nearest" });
        return;
    }

    if (target.closest("[hidden]")) {
        search.value = "";
        selectedBuff = null;
        filterCatalog();
    }
    target.focus({ preventScroll: true });
    target.scrollIntoView();
}

navigation.addEventListener("click", (event) => {
    const link = event.target.closest("a");
    if (!link || event.button || event.metaKey || event.ctrlKey || event.altKey || event.shiftKey) return;
    event.preventDefault();
    if (location.hash !== link.hash) history.pushState(null, "", link.hash);
    showLocation();
});
form.addEventListener("input", filterCatalog);
form.addEventListener("submit", (event) => event.preventDefault());
form.addEventListener("reset", () => requestAnimationFrame(filterCatalog));
window.addEventListener("hashchange", showLocation);
form.hidden = false;
showLocation();
