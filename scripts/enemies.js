(() => {
    const wiki = document.querySelector(".enemy-wiki");
    if (!wiki) return;

    const nav = wiki.querySelector(".enemy-tabs");
    const tabs = Array.from(nav.querySelectorAll("a"));
    const panels = tabs.map(tab => document.getElementById(tab.hash.slice(1)));
    const filters = wiki.querySelector(".enemy-controls");
    const search = wiki.querySelector("#enemy-search");
    const ring = wiki.querySelector("#enemy-ring");
    const count = wiki.querySelector("#enemy-count");
    const empty = wiki.querySelector(".enemy-empty");
    const cards = panels.map(panel => Array.from(panel.querySelectorAll(".enemy-card"), element => ({
        element,
        rings: element.dataset.rings ? element.dataset.rings.split(",") : [],
        terms: Array.from(element.querySelectorAll(
            ".enemy-card-top, .enemy-ability, .enemy-details dl > div:not(.enemy-spawn-areas)"
        ), field => field.textContent).join(" ").toLowerCase().replace(/\s+/g, " ")
    })));
    let active = 0;

    function render() {
        const words = search.value.toLowerCase().trim().split(/\s+/);
        let visible = 0;
        cards[active].forEach(card => {
            const ringMatches = !ring.value || (ring.value === "unverified"
                ? card.rings.length === 0 : card.rings.includes(ring.value));
            const show = ringMatches && words.every(word => card.terms.includes(word));
            card.element.hidden = !show;
            if (show) visible += 1;
        });
        count.textContent = `${visible} of ${cards[active].length} enemies`;
        empty.hidden = visible > 0;
    }

    function select(index) {
        active = index;
        tabs.forEach((tab, position) => {
            tab.setAttribute("aria-selected", String(position === index));
            tab.tabIndex = position === index ? 0 : -1;
            panels[position].hidden = position !== index;
        });
        render();
    }

    function followHash() {
        const target = document.getElementById(location.hash.slice(1));
        if (target?.id === "elites") {
            target.open = true;
            return;
        }
        const panel = target?.closest(".enemy-panel");
        if (target && !panel) return;

        const index = panels.indexOf(panel);
        if (target?.classList.contains("enemy-card")) {
            filters.reset();
            select(index);
            target.querySelector(".enemy-details").open = true;
            target.scrollIntoView();
        } else {
            select(index < 0 ? 0 : index);
        }
    }

    function activate(index) {
        select(index);
        if (location.hash !== tabs[index].hash) {
            history.pushState(null, "", tabs[index].hash);
        }
    }

    nav.setAttribute("role", "tablist");
    tabs.forEach((tab, index) => {
        tab.setAttribute("role", "tab");
        tab.setAttribute("aria-controls", panels[index].id);
        panels[index].setAttribute("role", "tabpanel");
        panels[index].setAttribute("aria-labelledby", tab.id);
        panels[index].tabIndex = 0;
        tab.addEventListener("click", event => {
            if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
            event.preventDefault();
            activate(index);
        });
        tab.addEventListener("keydown", event => {
            const next = {
                ArrowLeft: (index + tabs.length - 1) % tabs.length,
                ArrowRight: (index + 1) % tabs.length,
                Home: 0,
                End: tabs.length - 1
            }[event.key];
            if (next === undefined) return;
            event.preventDefault();
            activate(next);
            tabs[next].focus();
        });
    });

    filters.addEventListener("input", render);
    filters.addEventListener("submit", event => event.preventDefault());
    filters.addEventListener("reset", () => requestAnimationFrame(render));
    window.addEventListener("hashchange", followHash);
    filters.hidden = false;
    count.hidden = false;
    select(0);
    followHash();
})();
