import { effectMentions } from "./effect-links.js";

(() => {
    const form = document.querySelector(".effect-filters");
    const search = document.querySelector("#effect-search");
    const type = document.querySelector("#effect-type");
    const count = document.querySelector("#effect-count");
    const empty = document.querySelector("#effect-empty");
    const groups = Array.from(document.querySelectorAll(".effect-group"), (group) => ({
        element: group,
        count: group.querySelector("h2 span"),
        cards: Array.from(group.querySelectorAll(".effect-card"), (card) => ({
            element: card,
            text: card.textContent.toLowerCase().replace(/\s+/g, " "),
        })),
    }));

    function filterEffects() {
        const words = search.value.toLowerCase().trim().split(/\s+/).filter(Boolean);
        let matches = 0;
        for (const group of groups) {
            const selected = !type.value || group.element.id === type.value;
            let groupMatches = 0;
            for (const card of group.cards) {
                card.element.hidden = !selected || !words.every((word) => card.text.includes(word));
                if (!card.element.hidden) groupMatches++;
            }
            group.element.hidden = groupMatches === 0;
            group.count.textContent = groupMatches;
            matches += groupMatches;
        }
        count.textContent = `${matches} ${matches === 1 ? "effect" : "effects"}`;
        empty.hidden = matches > 0;
    }

    function revealAnchor() {
        if (location.hash === "#food-buffs" || location.hash.startsWith("#cooking-")) {
            const destination = new URL(document.querySelector("#food-buffs-link").href);
            destination.hash = location.hash;
            location.replace(destination);
            return;
        }
        const target = document.getElementById(location.hash.slice(1));
        if (!target?.closest(".effect-group")) return;
        search.value = "";
        type.value = "";
        filterEffects();
        target.scrollIntoView();
    }

    const aliases = JSON.parse(document.querySelector("#effect-mentions").textContent);
    const appendMentions = effectMentions("", aliases);
    for (const description of document.querySelectorAll(".effect-description")) {
        const text = description.textContent;
        description.replaceChildren();
        appendMentions(description, text, description.closest(".effect-card").id);
    }

    form.addEventListener("input", filterEffects);
    form.addEventListener("submit", (event) => event.preventDefault());
    form.addEventListener("reset", () => requestAnimationFrame(filterEffects));
    window.addEventListener("hashchange", revealAnchor);
    form.hidden = false;
    revealAnchor();
})();
