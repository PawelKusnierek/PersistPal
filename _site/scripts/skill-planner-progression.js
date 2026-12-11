export function indexTrees(categories) {
    const trees = new Map();
    for (const category of categories) {
        for (const tree of category.trees) {
            const nodes = new Map();
            for (const node of [...tree.passives, ...tree.actives, tree.ultimate]) {
                nodes.set(node.id, { ...node, threshold: node.requiredTreePoints });
                for (const child of [...(node.enhancers ?? []), ...(node.specializations ?? [])]) {
                    nodes.set(child.id, { ...child, parent: node, threshold: node.requiredTreePoints });
                }
            }
            trees.set(tree.id, { ...tree, category, nodes });
        }
    }
    return trees;
}

export function rank(ranks, id) {
    return ranks[id] ?? 0;
}

export function spent(ranks, rules) {
    return Object.values(ranks).reduce((total, value) => total + value * rules.pointCostPerRank, 0);
}

export function treeBudget(ranks, rules) {
    const points = spent(ranks, rules);
    const level = Math.ceil(points / rules.tree.pointsPerLevel);
    const gates = rules.tree.badgeGates.filter(gate => level > gate.fromCap);
    const normal = gates.filter(gate => gate.badge === "normal").length;
    const ultimate = gates.length - normal;
    const cap = gates.at(-1)?.toCap ?? rules.tree.initialLevelCap;
    return { points, level, cap, normal, ultimate };
}

export function buildBudget(plan, rules) {
    const totals = { normal: 0, ultimate: 0, points: 0, characterLevel: null };
    for (const ranks of Object.values(plan)) {
        const tree = treeBudget(ranks, rules);
        totals.normal += tree.normal;
        totals.ultimate += tree.ultimate;
        totals.points += tree.points;
    }
    const { firstCharacterLevel, lastCharacterLevel, badgesPerCharacterLevel, ultimateCharacterLevels } = rules.badges;
    for (let level = 1; level <= lastCharacterLevel; level += 1) {
        const earned = Math.max(0, level - firstCharacterLevel + 1) * badgesPerCharacterLevel;
        const ultimate = ultimateCharacterLevels.filter(milestone => milestone <= level).length;
        if (earned - ultimate >= totals.normal && ultimate >= totals.ultimate) {
            totals.characterLevel = level;
            break;
        }
    }
    return totals;
}

export function prerequisites(tree, node, ranks, rules) {
    const earlier = [...tree.nodes.values()]
        .filter(other => other.threshold < node.threshold)
        .reduce((total, other) => total + rank(ranks, other.id) * rules.pointCostPerRank, 0);
    const missing = node.threshold - earlier;
    if (missing > 0) {
        return `Spend ${missing} more ${missing === 1 ? "point" : "points"} on skills below the ${node.threshold}-point gate.`;
    }
    if (node.parent && rank(ranks, node.parent.id) < rules.activeSkill.baseRanksRequiredForEnhancers) {
        return `Unlock ${node.parent.name} first.`;
    }
    if (node.kind === "specialization") {
        const enhanced = node.parent.enhancers.reduce((total, enhancer) => total + rank(ranks, enhancer.id), 0);
        const remaining = rules.activeSkill.enhancerRanksRequiredForSpecialization - enhanced;
        if (remaining > 0) {
            return `Add ${remaining} more enhancer ${remaining === 1 ? "rank" : "ranks"} to ${node.parent.name}.`;
        }
    }
    return "";
}

export function changeRank(plan, tree, node, delta, rules) {
    const ranks = plan[tree.id] ?? {};
    const current = rank(ranks, node.id);
    const next = current + delta;
    if (next < 0 || next > node.maxRank) {
        return { error: next < 0 ? "This skill has no ranks to remove." : "This skill is at its maximum rank." };
    }

    const updated = { ...ranks };
    if (next) {
        const error = prerequisites(tree, node, ranks, rules);
        if (error) return { error };
        if (node.kind === "specialization" && rules.activeSkill.maxSelectedSpecializations === 1) {
            for (const rival of node.parent.specializations) delete updated[rival.id];
        }
        updated[node.id] = next;
    } else {
        delete updated[node.id];
    }
    if (delta < 0) {
        for (const other of tree.nodes.values()) {
            if (rank(updated, other.id) && prerequisites(tree, other, updated, rules)) {
                return { error: `Remove ${other.name} first. It depends on this point.` };
            }
        }
    }
    const budget = treeBudget(updated, rules);
    if (budget.level > budget.cap) return { error: "This tree has no more points available." };
    const result = { ...plan, [tree.id]: updated };
    if (!budget.points) delete result[tree.id];
    if (buildBudget(result, rules).characterLevel === null) {
        return { error: "This upgrade exceeds the character's lifetime Badge supply." };
    }
    return { plan: result };
}

export function restorePlan(saved, trees, rules) {
    let plan = {};
    for (const tree of trees.values()) {
        const ranks = saved?.[tree.id];
        if (!ranks || typeof ranks !== "object") continue;
        const nodes = [...tree.nodes.values()].sort((first, second) =>
            first.threshold - second.threshold || Number(first.kind === "specialization") - Number(second.kind === "specialization")
        );
        for (const node of nodes) {
            if (!Number.isInteger(ranks[node.id])) continue;
            const target = Math.min(ranks[node.id], node.maxRank);
            for (let amount = 0; amount < target; amount += 1) {
                const result = changeRank(plan, tree, node, 1, rules);
                if (!result.plan) break;
                plan = result.plan;
            }
        }
    }
    return plan;
}
