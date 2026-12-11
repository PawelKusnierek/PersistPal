# Persist Online patch review

Ask an agent to **run the Persist Online patch review** after the launcher has installed a patch. The agent can follow this checklist from the repository root. The script runs offline on Python 3.10+ and uses the standard library.

## Before updating the site

1. Check the working tree for in-progress edits. Open the official patch notes for the installed build and compare its version with the one printed by the script. If the launcher and the notes are on different versions, label the results with the installed version and review the intended version before recording it.
2. Run the checks for the affected features. The default commands read the client and the site data and report differences. Keep client files, private paths, and raw exports outside the repository.
3. Use the client data, patch notes, and in-game evidence together. Record unresolved fields explicitly and verify changed pages and their tracked generated output before recording the review.

## Modifiers

```powershell
python -B _maintenance/patch_review.py modifiers --show-text
```

The default installation is `%USERPROFILE%\AppData\Local\Persist Online`. Set `--client-root` to the install folder or its `packages/Persist` folder for a different installation. Use an installed Python executable directly if the Windows `python` alias opens the Microsoft Store.

The check reads the shared `mod` keys and English `mod_en` strings from the two localization bundles under `packages/Persist/PersistOnlineClient_Data/StreamingAssets/aa/StandaloneWindows64`. It joins rows by localization entry ID, pairs names with `_description` keys, and compares them with the last reviewed version using the localization key and a hash of the effect text. It also checks which client names appear in `modifiers.json`. `--show-text` displays the current effect wording for added or changed entries in the terminal.

The slot check reads each `Mod` gameplay record in `resources.assets` and follows the Windows client's `GetAvailableModsForItem` lookup in `GameAssembly.dll`. The lookup uses the `ItemType` and `ModType` enums from `global-metadata.dat`. The game uses one `Weapon` item type for both weapon slots. The check reports names present only in localization separately from the gameplay catalog.

The value check follows the three tier value graphs from each gameplay record. It evaluates each at the full-progress input used by `Mod.GetTierMaxValue`, selects the highest result, and uses the record's integer or percentage format. The site shows the maximum for one modifier on one item. The reader reports unfamiliar graph layouts as unverified, so these rows can be reviewed without changing their existing values.

1. Add names with matching gameplay records to `modifiers.json` with an accurate summary of their effect. Keep the current `Effect (Short Name)` heading format. Hold localization-only names outside the site catalog until they have gameplay records. If a previously verified record disappears, check the installed build and report the change before removing its row.
2. Sync the tracked `_site/modifiers.json` after editing the source catalog. Review the proposed slot and maximum changes, then run `python -B _maintenance/patch_review.py modifiers --apply-slots --apply-values`. The two options can also be run separately. Use `"maxValue": null` for new rows whose caps still need verification.
3. If the modifier pools change, check the category names, eligible slots, and examples in `modifiers.html` against the client lookup and gameplay records. Preview the modifiers page and check search, the **All** view, and a slot filter. If the page or script changed, refresh its tracked counterpart in `_site` as well.
4. Run `python -B _maintenance/patch_review.py modifiers --record` after reviewing the data and recording any unknowns. Review the diff for both the catalog and `_maintenance/modifiers-baseline.json`, then rerun the default check. It should report zero changes against the recorded client. Explain any unresolved coverage gaps in the patch review summary.

If the gameplay check errors after a patch, use `--text-only` to continue reviewing names and effects. If the file format, compiled lookup, or value graph layout changed, verify it against the new client and rerun the read-only check before applying gameplay changes. If the localization check errors, look for renamed bundles or tables and rerun the check with the updated reader. Use the previous baseline from Git to reproduce an earlier text comparison.

## Augmentations

The Modifiers page explains augmentations above the catalog. In client `0.7.0.11`, `ItemTooltip.UpdateAugmented` loads a separate `ItemMod` slot, resolves its effect through `ResourceManager.GetMod`, and passes the slot and item quality to `Utility.GetModCurrentValue`. That function uses the slot's tier and progress with the regular modifier's tier values. The tooltip for a Good Bushwhacker showed Necrotic at `+4.64%` weapon damage against non-elite zombies, above Lucky's regular modifier upgrade track.

Review the explanation after patches that change augmentations. Verify the roll pool and the starting tier and progress bounds for augmentations before documenting their possible ranges. The **Max Upgraded Value** column shows fully upgraded limits for regular modifiers.

## Build Planner

```powershell
python -B _maintenance/patch_review.py skills
```

Run this read-only check on every patch review. It compares the installed client's character trees, skills, English tooltip templates and rank tables with the planner catalog. The first export uses Windows client `0.7.0.12`. It reads `SkillSystemSpec`, `SkillSpec` and their referenced gameplay records in `resources.assets`, with English names and templates resolved through the `skill` localization tables. The client arrays for passives, actives and ultimates define tree membership. [Planner catalog](../_data/skill_trees.json)

- Use the tree and node IDs in saved builds. Tree IDs come from localization keys and node IDs come from gameplay asset names. The arrays preserve the client order of slots within each tree. Keep the two specializations under their base active.
- `pointCostPerRank` records the one-point purchase cost. `maxRank` is the number of ranks the client defines for that node. `requiredTreePoints` preserves the node's serialized tree-point threshold. Recheck badge acquisition, cap requirements and skill prerequisites against the installed build using the verification steps in the progression reference. [Badge and skill progression](skill-progression.md)
- For `staminaCost` and `cooldownSeconds`, index `values` by the rank of `rankSource` minus `firstRank`. The rank source is the corresponding enhancer for actives and the skill itself for ultimates. Each table contains the static lookup values. `customHandling` marks skills whose behavior can change when a cost or cooldown applies. Verify those against the in-game tooltip and skill behavior before showing an effective value. The `xpCurves` entries preserve the client lookup indexed by tree level.
- `descriptionTemplates` preserves the input strings for review. The planner uses [the tooltip export](../_data/skill_tooltips.json), which resolves the linked English strings, keywords, rank lookups and armor tables. After reviewing tooltip changes, regenerate it with `python -B _maintenance/patch_review.py skills --export-tooltips`. The read-only check reports descriptions with unresolved effects. Review a passive rank series, an active with Impact ranks, an armor table and a specialization in the preview.

Review additions, removals and changed trees against the installed build before exporting with `python -B _maintenance/patch_review.py skills --export`. When layouts change, verify the reader against the new client and update its reviewed version first. Review the JSON diff and rerun the read-only check. Once the planner consumes the data, preview a changed passive, an enhanced active, an ultimate and a profession tree.

Review the artwork on skill-tree or icon changes. With FFmpeg on the path, run `python -B _maintenance/patch_review.py skills --export-icons` on the reviewed client version. The export resolves the chooser sprites in `RankingIconsCharacter`, reads the icon and specialization-overlay pointers from each purchased skill definition, and uses the client’s enhancer and badge sprites. It writes web-sized atlases to `images/skill-planner/` and their coordinates to `_data/skill_planner_art.json`. Check the chooser, an active row with both specializations, and an ultimate banner in the preview.

## Item rarity colors

Recheck the [item rarity palette](rarity-colors.md) when a patch changes item qualities or their display colors. The reference documents the client lookup and RGB conversion to verify before updating the hex values.

## Weapons

```powershell
python -B _maintenance/patch_review.py weapons
```

Run this read-only check on every patch review. It compares the Windows client with `_data/weapons.json` and reports added or removed types, added or missing weapons, and changed roll bounds by weapon, quality and stat. It reads `Weapon`, `WeaponTag`, `WeaponRange`, and `Ammo` assets in `resources.assets` and resolves inventory names through the English `items` localization tables. The same check follows each active weapon's inventory Sprite to its streamed Texture2D and verifies the client and web image hashes in `_data/weapon_sprites.json`.

The export excludes records flagged `NotInGame`, the unarmed Punch, and the Other melee weapons type (weapons with only the generic melee tag). Before restoring that type, verify that those weapons can drop in-game, then remove its entry from `UNPUBLISHED_TYPES`. Include active weapons that gain a dedicated subtype. When the check reports a new active client tag, verify the in-game type name and add the mapping to `GROUPS` before exporting.

The roll calculations were reviewed in Windows client `0.7.0.12`. Recheck these methods in `GameAssembly.dll` on a new build.

- `ItemTooltip.GetRollBoundItems` uses normalized bounds 0 and 1 for the secondary rolls. It can narrow the main roll to the selected item level or crafting refinement. The wiki shows the full quality envelope.
- `Utility.GetScaledWeaponDamage` applies cumulative quality factors of 1, 1.4, and 1.5 for each subsequent step. `StaticValues.GetWeaponMinMaxDiff` supplies ±10% at Poor and ±20% above Poor. The improvised branch fixes the scaling tier to Common and applies the 0.85 damage factor. DPS is damage divided by the base attack interval. Melee attack speed is the reciprocal of that interval in seconds, and ranged fire rate is 60 divided by it.
- `Utility.GetCriticalHitChance`, `GetCriticalHitDamageMultiplier`, and `GetHeadshotDamageMultiplier` use the secondary roll factor `0.25 + 0.15 × quality index + 0.75 × roll`, with Poor at index 0. The damage columns show the bonus above the normal hit multiplier. The melee tooltip omits headshot damage.
- `StaticValues.GetMaxDurabilityRollRange` supplies the generic durability bounds shown by `ItemTooltip.GetCraftedMaxDurabilityRange`. These are documented once on the wiki because they apply by quality across crafted equipment.

The reader stops on unrecognized record layouts or custom damage graphs. Review those records before changing the decoder. After verifying the formulas and display fields, update the reviewed version in `persist_weapons.py`, run `python -B _maintenance/patch_review.py weapons --export`, and repeat the read-only check. Preview `/weapons/` and check category links, search, a quality change, a melee attack speed, a ranged fire rate, and a weapon deep link. The official weapon balance notes provide an independent historical check for raw values such as AK-47 base damage and M500 critical chance. [Official weapon balance notes](https://www.persist.online/blogwp/pre-alpha-patchnotes-v-0-6-0-94-2/)

When active sprites are added or changed, review the client textures, then regenerate the approved inventory images.

```powershell
python -m pip install Pillow
python -B _maintenance/patch_review.py weapons --export-sprites
```

The export writes lossless transparent WebP thumbnails to `images/weapon-sprites/` and updates the manifest. The reader supports full-texture DXT5 sprites stored in `resources.assets.resS` and reports unsupported atlas or texture layouts by weapon. Review the rendered sprite on expanded ranged and melee entries at desktop and mobile widths, then confirm the read-only check reports a full match. Keep the original client texture data in the local installation.

## Enemies

```powershell
python -B _maintenance/patch_review.py enemies
```

Run this read-only check on each patch. It compares the wiki with the client’s `Enemy`, `NPC`, archetype, group, encounter table, effect and attack command assets in `resources.assets`. English names come from the client’s localization bundles. The reader was verified on Windows client `0.7.0.12`.

- A configured ring comes from a numbered encounter table linked through its group to the prototype. Both weights must be positive. The lowest such ring can belong to a tutorial or quest. A group with a zero-weight link and no enabled links appears as disabled. Untagged or unlinked records have an unverified ring. Spawn areas follow positive-capacity day and night table references in enabled `Monsterhome` and `NPCHome` prefabs and match their hierarchy names to the client’s `WorldMapLayout`. Server spawn placement and live probabilities need in-game evidence.
- The wiki consolidates repeated prototypes by English name, grade and element, and also by faction for combat NPCs. The Enclave and Survivors are excluded from the enemy NPC catalog. Generic elite variants are omitted. Elite-grade records with distinct names appear in Named Elites, with their original enemy category shown on their cards. A player’s faction reputation can affect hostility. Base HP and Base XP come from records linked to the minimum ring. For NPCs, the export displays these fields only when the prototype turns on the custom value.
- Client entries with unverified rings stay in `_data/enemies.json`. Set `show_unverified_enemies: true` in `enemies.html` to preview them. During patch review, newly verified ring links make an entry visible automatically. Use `observed_spawns` in `_data/enemy_abilities.yml` for field-confirmed encounters with a known spawn mechanic and an unknown minimum ring. Rotworms are visible through this rule.
- The read-only check also compares mutant attack command names, animal attack animations, linked effects and NPC weapons. Command names describe an archetype’s client assets. Review individual overrides and numeric effects against live encounters before adding them to the wiki. [Ability summaries](../_data/enemy_abilities.yml)

After reviewing layout and encounter changes, update the verified version in `persist_enemies.py` and run the export. Install UnityPy, NumPy and Pillow to regenerate portraits when the game models or artwork change.

```powershell
python -B _maintenance/patch_review.py enemies --export
python -m pip install UnityPy numpy Pillow
python -B _maintenance/patch_review.py enemies --export-art
```

The art export writes web-sized monochrome previews of client meshes in bind pose. NPCs use client portraits when available, with stronghold emblems or the shared NPC icon as fallbacks. Review new thumbnails and remove unreferenced images after confirming the manifest. Preview `/enemies/` at desktop and mobile widths. Check all five tabs, Elite mechanics, search, the ring filter, a named elite’s spawn area and direct link, and the shared navigation. Review the generated site diff and rerun the read-only comparison. [Catalog](../_data/enemies.json) · [Artwork manifest](../_data/enemy_art.json)

## Buffs & Debuffs

```powershell
python -B _maintenance/patch_review.py effects
```

Run this read-only check on each patch. It compares the effects in `resources.assets` and the English `effect` localization table with [the web catalog](../_data/effects.json). It also checks the streamed texture data behind the icon atlas. Review the installed client version and update the reader after verifying layout changes.

- The catalog for Windows client `0.7.0.12` covers physical, mental and elemental debuffs, buffs, and food buffs. The Recipes & Food Buffs page uses the food buff entries. Immunity records are excluded from Buffs.
- Use the client's effect type and English tooltip for the initial classification and description. The catalog reads fixed base durations, tick intervals and stack limits from effect records. Some functional durations resolve to constant integer assets. Cooking values come from the tier pointers and description graphs in each effect group.
- The reader evaluates supported effect descriptions with the same graph reader as the Build Planner. After updating the planner's skill trees and tooltip export, rerun the effect check. Preserve missing icons and unresolved details as such. A related skill tooltip is shown with its own label when it is available.
- Preserve the public fragments used by [effect links](../_data/effect_links.yml). Keep enemy summaries linked to the applicable catalog entries.
- With FFmpeg on the path, run `python -B _maintenance/patch_review.py effects --export` to update the catalog, atlas, and navigation icon. Preview `/buffs-and-debuffs/` on desktop and mobile. Test search, a category filter and a direct link. Check links from Enemies, Modifiers, and the Build Planner's skill inspector, then review the generated files and run the read-only check again.

## Recipes & Food Buffs

```powershell
python -B _maintenance/patch_review.py cooking
```

Run this read-only check on each patch. It compares [the cooking catalog](../_data/cooking.json) with `CookingRecipe` assets in `resources.assets`. The reader for Windows client `0.7.0.12` follows each recipe's outcome and ingredient item pointers, records ingredient quantities and item qualities, and resolves English names through the same item localization tables as Weapons. It reads qualities from both `Consumable` and `Commodity` records. The outcome also supplies its inventory sprite and `Effects/Gain` consume modifiers. Recipes are sorted by item quality and then by English name. Food buff tiers follow the `EffectGroup` pointers and use the descriptions, base durations and icons in [the effect catalog](../_data/effects.json).

The export includes each cooking recipe whose outcome lacks the `NotInGame` flag. It links an ingredient to its recipe when the ingredient is another cooking outcome. Recipe unlocks and server-side availability require in-game verification.

Review additions, removals and changed links against the installed client. If the record layout or effect groups change, verify the reader and update the effect export first. With FFmpeg on the path, run `python -B _maintenance/patch_review.py cooking --export` to refresh the catalog and [recipe icon atlas](../images/cooking-recipes.webp), then repeat the read-only comparison. At `/recipes-and-food-buffs/`, test search by buff and ingredient, open the recipes for a buff family and a single tier, and follow a cooked ingredient to its recipe. Check the inventory icons, rarity order and colours on desktop and mobile. Check that old food buff deep links on `/buffs-and-debuffs/` open the moved entries.

## World map

The Windows client `0.7.0.11` builds the in-game map from several layers. The paths in this table are relative to `packages/Persist/` in the local installation.

| File | Verified map content |
| --- | --- |
| `PersistOnlineClient_Data/globalgamemanagers` | Unity's resource index. It lists the map layout, settings, tiles, masks, paint, icons, font, and nine map shader resource keys. |
| `PersistOnlineClient_Data/resources.assets` | The `WorldMapLayout` JSON `TextAsset`, 39 terrain tile records, 39 fog tile records, 18 zone mask records, three paint textures, and eight faction emblem records. The layout includes 130 zone records and eight stronghold records, plus layer and placement metadata. |
| `PersistOnlineClient_Data/resources.assets.resS` | Streamed texture data referenced by all 78 terrain and fog tile records. |
| `PersistOnlineClient_Data/globalgamemanagers.assets` | Unity script records for components such as `WorldMapMenu`, `WorldMapPictures`, `WorldMapPieces`, and `WorldMapFog`. |
| `GameAssembly.dll` and `PersistOnlineClient_Data/il2cpp_data/Metadata/global-metadata.dat` | Compiled map controller, rendering components, and their type and resource references. |
| `PersistOnlineClient_Data/StreamingAssets/aa/StandaloneWindows64/` | Localization bundles for map interface text. |

```powershell
python -B _maintenance/patch_review.py map
```

The read-only check compares the package version and a content hash of the layout, font, and textures used by the web export. After reviewing a change, install the export dependencies in your Python environment and regenerate the site assets.

```powershell
python -m pip install Pillow numpy texture2ddecoder
python -B _maintenance/patch_review.py map --export
```

The exporter reads the local files, composes the terrain and visible area layers, and writes a WebP overview, detail tiles, and `images/world-map/manifest.json` as one flat set. Each export overwrites the current images and manifest and removes obsolete tiles and old versioned export folders. The manifest preserves the client version, source hash, and coordinate bounds for patch review; `/map/` always loads the files in `images/world-map/`. The web map shows all available districts and uses its own zoom controls. Fog and live player markers are part of the in-game view. District shading and lettering placement can differ slightly from the Unity renderer.

After export, review `/map/` at desktop and mobile widths. Compare coastal joins, zone boundaries, and a few known landmarks against the game. Test wheel and pinch zoom, drag, and Fit. Rerun the read-only check and confirm that it reports a match. Keep raw resources, fonts, and player data in the local installation.

## Adding another feature

Add a subcommand in `patch_review.py` with the feature's read-only comparison. Document its client inputs, the site files it owns, which fields can be verified, how to handle missing entries, and how to verify the affected page. Keep reviewed baselines under `_maintenance/` so checks remain independent. The localization reader can be reused for quest and NPC text. Maps will need a separate check for tiles, coordinate bounds, and marker records.
