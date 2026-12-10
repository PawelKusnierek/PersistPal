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

## Item rarity colors

Recheck the [item rarity palette](rarity-colors.md) when a patch changes item qualities or their display colors. The reference documents the client lookup and RGB conversion to verify before updating the hex values.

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
