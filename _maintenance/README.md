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

1. Add confirmed new names to `modifiers.json` with an accurate summary of their effect. Keep the current `Effect (Short Name)` heading format. For renames, carry over the existing row's evidence. Investigate absent entries before removing them. The client may carry inactive entries or retain text after a balance change.
2. Verify slot eligibility and maximum rolls separately using patch notes or in-game evidence. Preserve prior values unless new evidence supersedes them. Use `"validSlots": []` and `"maxValue": null` for unknown values. The localization comparison only covers names and effects, so always review balance changes even when it reports zero differences.
3. Sync the tracked `_site/modifiers.json` to the source catalog. Preview the modifiers page and check search, the **All** view, and a slot filter. If the page or script changed, refresh its tracked counterpart in `_site` as well.
4. Run `python -B _maintenance/patch_review.py modifiers --record` after reviewing the data and recording any unknowns. Review the diff for both the catalog and `_maintenance/modifiers-baseline.json`, then rerun the default check. It should report zero changes against the recorded client. Explain any unresolved coverage gaps in the patch review summary.

If the check errors after a patch, check whether the launcher moved or renamed the bundles, the Unity file format changed, or localization keys moved. Update the reader or its inputs against a known client and rerun the read-only check before changing the catalog or baseline. Use the previous baseline from Git to reproduce an earlier comparison.

## Adding another feature

Add a subcommand in `patch_review.py` with the feature's read-only comparison. Document its client inputs, the site files it owns, which fields can be verified, how to handle missing entries, and how to verify the affected page. Keep reviewed baselines under `_maintenance/` so checks remain independent. The localization reader can be reused for quest and NPC text. Maps will need a separate check for tiles, coordinate bounds, and marker records.
