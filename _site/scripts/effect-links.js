export function effectLink(base, id, label) {
    const link = document.createElement("a");
    link.className = "effect-reference-link";
    link.href = base + "#" + id;
    link.textContent = label;
    return link;
}

export function effectMentions(base, aliases) {
    const entries = Object.entries(aliases).sort(([a], [b]) => b.length - a.length);
    const targets = new Map(entries.map(([name, id]) => [name.toLowerCase(), id]));
    const escaped = entries.map(([name]) => name.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
    const pattern = new RegExp("(?<![\\p{L}\\p{N}])(?:" + escaped.join("|") + ")(?![\\p{L}\\p{N}])", "giu");
    return (parent, text, omit) => {
        let cursor = 0;
        for (const match of text.matchAll(pattern)) {
            const id = targets.get(match[0].toLowerCase());
            if (id === omit) continue;
            parent.append(text.slice(cursor, match.index), effectLink(base, id, match[0]));
            cursor = match.index + match[0].length;
        }
        parent.append(text.slice(cursor));
    };
}
