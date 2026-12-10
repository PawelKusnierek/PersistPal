(() => {
    const wiki = document.querySelector(".weapons-wiki");
    const controls = wiki.querySelector(".weapons-controls");
    const search = wiki.querySelector("#weapon-search");
    const quality = wiki.querySelector("#weapon-quality");
    const count = wiki.querySelector("#weapon-count");
    const groups = [...wiki.querySelectorAll(".weapons-group")].map((section) => ({
        section,
        label: section.querySelector("h2").textContent,
        link: wiki.querySelector(`.weapons-types a[href="#${section.id}"]`),
        entries: [...section.querySelectorAll(".weapon-entry")]
    }));
    const total = groups.reduce((sum, group) => sum + group.entries.length, 0);

    function updateVisibility() {
        const terms = search.value.toLowerCase().trim().split(/\s+/).filter(Boolean);
        let visible = 0;
        for (const { section, label, link, entries } of groups) {
            let groupVisible = 0;
            for (const entry of entries) {
                const text = `${entry.dataset.name} ${entry.dataset.ammo} ${label}`.toLowerCase();
                entry.hidden = !terms.every((term) => text.includes(term));
                groupVisible += Number(!entry.hidden);
            }
            section.hidden = link.hidden = groupVisible === 0;
            visible += groupVisible;
        }
        count.textContent = visible
            ? `Showing ${visible} of ${total} weapons`
            : "No weapons match your filters.";
    }

    function updateQuality() {
        for (const { entries } of groups) {
            for (const entry of entries) {
                const rows = [...entry.querySelectorAll("[data-quality]")];
                const selected = rows.find((row) => row.dataset.quality === quality.value) || rows[0];
                if (!selected) continue;

                for (const row of rows) {
                    row.classList.toggle("is-selected", row === selected);
                }
                for (const field of entry.querySelectorAll("[data-stat]")) {
                    field.textContent = selected.querySelector(`[data-field="${field.dataset.stat}"]`).textContent.trim();
                }
            }
        }
    }

    function openLinkedWeapon() {
        const entry = document.getElementById(location.hash.slice(1));
        if (!entry?.classList.contains("weapon-entry")) return;

        if (entry.hidden) {
            search.value = "";
            updateVisibility();
        }
        entry.open = true;
        entry.scrollIntoView();
    }

    search.addEventListener("input", updateVisibility);
    quality.addEventListener("change", updateQuality);
    window.addEventListener("hashchange", openLinkedWeapon);
    controls.hidden = count.hidden = false;
    updateVisibility();
    updateQuality();
    openLinkedWeapon();
})();
