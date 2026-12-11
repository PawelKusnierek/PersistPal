# Skill Tree Planner progression

Reviewed against the Windows client `0.7.0.12`. The planner can read [progression rules](../_data/skill_progression.json) through `site.data.skill_progression` and [the node catalog](../_data/skill_trees.json) through `site.data.skill_trees`.

## Badge supply

Each character earns one badge at each character level from 10 through 85, inclusive. The rewards at levels **45, 55, 65, 75 and 85** are Ultimate Badges. Every other reward in that range is a Normal Badge. The lifetime supply is **71 Normal and 5 Ultimate**. The supply is shared by all skill trees on that character. For a character level `L`, count the reward levels through `L` within the 10–85 range, then subtract the number of Ultimate rewards to get the Normal total. [Badge rework patch notes](https://www.persist.online/blogwp/pre-alpha-patchnotes-v-0-6-0-85/)

| Character level | Normal earned | Ultimate earned |
| ---: | ---: | ---: |
| 9 | 0 | 0 |
| 10 | 1 | 0 |
| 44 | 35 | 0 |
| 45 | 35 | 1 |
| 46 | 36 | 1 |
| 55 | 44 | 2 |
| 65 | 53 | 3 |
| 75 | 62 | 4 |
| 85 and up | 71 | 5 |

The June 2026 progression overhaul introduced character-level rewards. Patch `0.6.0.85` then consolidated the lower tiers into a single Normal Badge pool and reserved a second pool for the final gate. The installed client's Badge tooltips specify the two totals and the one-reward-per-level schedule. [Progression overhaul](https://www.persist.online/blogwp/developer-update-progression-overhaul-part-1/) · [Badge rework patch notes](https://www.persist.online/blogwp/pre-alpha-patchnotes-v-0-6-0-85/)

## Caps and skill requirements

- Every tree has its own skill level and point budget. Its starting level cap is 10. Normal Badges raise the cap in successive five-level steps through 45. An Ultimate Badge raises the cap from 45 to 50. A tree with a cap of 50 consumes seven Normal Badges and one Ultimate Badge.
- To invest a badge in the current client, reach the existing cap and spend that many skill points in the tree. For example, the 45 → 50 gate requires tree level 45 and 45 points spent. The new cap allows further skill leveling. Points become available as the tree levels up, at one point per tree level.
- For each selected node, satisfy its `requiredTreePoints` using ranks from the **same tree** whose effective thresholds are strictly lower. A node at threshold 25 needs 25 points from nodes below threshold 25. Other nodes at threshold 25 and the node's own ranks contribute zero to that prerequisite. The threshold for an enhancer or specialization is inherited from its base active.
- The base active needs one rank before an enhancer can be bought. A specialization needs ten ranks across that active's Cooldown, Stamina and Impact enhancers, plus the active's base point. Buy at most one of the two specializations for one further point.
- An ultimate uses a 45-point prerequisite. Its first rank therefore needs a tree budget of at least 46 and the 50 cap. Each additional rank uses a point, so all five ranks require a budget of 50. Apply the current client's spent-point checks when interpreting the older skill-system announcement's example of buying all five ranks at tree level 46. [Original skill-system patch notes](https://www.persist.online/blogwp/patchnotes-v-0-5-0-36/)

## Calculate the minimum character level

1. Validate the selected ranks, earlier-point thresholds and active skill prerequisites. Report the unmet requirement if the selection fails. Increasing character level alone cannot repair missing prerequisite allocations.
2. Sum the rank costs within each tree. This is the minimum tree level budget for the selection. Choose the smallest cap that covers that budget, or use the explicitly requested cap if the build plans extra room to grow. Include every badge gate up to that cap. A total of 11 points needs a cap of 15, while 10 points fit at the starting cap.
3. Sum Normal and Ultimate Badge demand across all trees. Find the first character level from 1 through 85 whose cumulative supply meets **both** totals. A budget above 71 Normal or 5 Ultimate Badges is impossible. A build within all starting caps can have a badge-based minimum character level of 1.
4. Report the required tree levels alongside the badge-based character level. Players still have to earn tree XP to reach those levels. Equipment requirements and other conditions for using individual abilities are tracked separately.

| Example build | Normal required | Ultimate required | Earliest character level from badges |
| --- | ---: | ---: | ---: |
| Two trees with 10 points each | 0 | 0 | 1 |
| One tree with 11 points | 1 | 0 | 10 |
| One tree with 45 points and no ultimate | 7 | 0 | 16 |
| One valid tree with 45 earlier points and one ultimate rank | 7 | 1 | 45 |
| Two valid trees with an ultimate each | 14 | 2 | 55 |
| Five valid trees with an ultimate each | 35 | 5 | 85 |
| A build needing 36 Normal and one Ultimate Badge | 36 | 1 | 46 |
| A build needing six Ultimate Badges | At least 42 | 6 | Impossible |

For an existing character, count badges already invested in other trees alongside the desired caps. The reset preview can refund badges from a tree and lower its cap and level. The planner’s minimum-level calculation assumes the character can allocate their full earned supply to the planned build. [Amnesia Pill progression update](https://www.persist.online/blogwp/developer-update-progression-overhaul-part-2/)

## Recheck after a patch

- Check `Utility.GetEarnedBadges`, `Utility.GetBadgeForLevel` and `StaticValues` for the reward range and milestones. Compare with the English client tooltip entries `tooltip_badge_default_description` and `tooltip_badge_ultimate_description`.
- Check the cap array `StaticValues.MaxSkillSystemLevelPerGate` and `SkillSystemUtils.GetBadgeForGate`. In `SkillTree.UpdateData`, the total from `GetSpentLevels` feeds the badge requirement. `SkillTree.UpdateGateBadges` compares the current tree level with the gate and calculates missing spent points. `SkillTreeGateBadge.get_CanSpend` requires the ready gate, the matching badge and zero missing points.
- Check `SkillSystemUtils.GetUnspentLevels`, `GetRequiredPoints`, `GetPointsSpentBefore` and `IsSkillLocked`. These give the point budget and the strict earlier-threshold prerequisite. `GetSpecializationEnhancementLevels` sums enhancement ranks while excluding specializations.
