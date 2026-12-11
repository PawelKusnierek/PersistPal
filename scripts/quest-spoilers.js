(() => {
    const spoilers = [...document.querySelectorAll("#quests-content details.expandable-section[id]")];
    if (!spoilers.length) return;

    function openLinkedSpoiler() {
        let id;
        try {
            id = decodeURIComponent(window.location.hash.slice(1));
        } catch {
            return;
        }

        const spoiler = spoilers.find((item) => item.id === id);
        if (!spoiler) return;

        spoiler.open = true;
        spoiler.scrollIntoView();
    }

    for (const spoiler of spoilers) {
        spoiler.addEventListener("toggle", () => {
            if (spoiler.open) {
                if (window.location.hash !== `#${spoiler.id}`) {
                    window.location.hash = spoiler.id;
                }
            } else if (window.location.hash === `#${spoiler.id}`) {
                history.replaceState(history.state, "", `${window.location.pathname}${window.location.search}`);
            }
        });
    }

    window.addEventListener("hashchange", openLinkedSpoiler);
    openLinkedSpoiler();
})();
