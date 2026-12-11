"""Compare a locally installed Persist Online patch with reviewed site data."""

import argparse
import hashlib
import json
import os
import re
import struct
import sys
import tempfile
from pathlib import Path

from persist_cooking import ICON_ATLAS as COOKING_ATLAS, installed_cooking
from persist_effects import ATLAS_NAME as EFFECT_ATLAS, installed_effects
from persist_localization import read_table
from persist_enemies import VERIFIED_VERSION as ENEMIES_VERSION, installed_enemies
from persist_mod_slots import installed_modifier_gameplay
from persist_skills import VERIFIED_VERSION as SKILLS_VERSION, installed_skills
from persist_weapon_sprites import read_sprite_sources, render_sprite
from persist_weapons import VERIFIED_VERSION as WEAPONS_VERSION, installed_weapons
from persist_world_map import review_map


MAINTENANCE = Path(__file__).resolve().parent
REPO = MAINTENANCE.parent
DEFAULT_INSTALL = Path(os.environ.get("USERPROFILE") or Path.home()) / "AppData/Local/Persist Online"
VERSION = re.compile(r"[0-9]+(?:\.[0-9]+)+")
MOD_KEY = re.compile(r"mod_[a-z0-9_]+")


def read_json(path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def version_parts(version):
    if not isinstance(version, str) or not VERSION.fullmatch(version):
        raise ValueError("Expected a dotted numeric client version")
    return tuple(map(int, version.split(".")))


def replace_text(path, contents):
    with tempfile.TemporaryDirectory(dir=path.parent) as temp_dir:
        candidate = Path(temp_dir) / path.name
        candidate.write_text(contents, encoding="utf-8", newline="\n")
        candidate.replace(path)


def installed_modifiers(package):
    bundles = package / "PersistOnlineClient_Data/StreamingAssets/aa/StandaloneWindows64"
    keys = read_table(bundles / "localization-assets-shared_assets_all.bundle", "mod")
    english = read_table(bundles / "localization-string-tables-english(en)_assets_all.bundle", "mod", "en")
    if keys.keys() != english.keys() or len(set(keys.values())) != len(keys):
        raise ValueError("The modifier localization tables have different IDs or duplicate keys")

    text = {key: english[entry_id].strip() for entry_id, key in keys.items()}
    names = {key for key in text if not key.endswith("_description")}
    if (not names or not all(MOD_KEY.fullmatch(key) for key in names)
            or set(text) != names | {f"{key}_description" for key in names}
            or not all(text.values())):
        raise ValueError("Expected a modifier name and description for each localization key")
    records = {key: (text[key], text[f"{key}_description"]) for key in sorted(names)}
    if len({name.casefold() for name, _ in records.values()}) != len(records):
        raise ValueError("Duplicate modifier display names require manual catalog matching")
    return records


def site_names(catalog):
    names = {}
    for heading in catalog:
        match = re.search(r"\(([^()]*)\)$", heading)
        if not match or match[1].casefold() in names:
            raise ValueError("Every site modifier needs a unique short name in parentheses")
        names[match[1].casefold()] = heading
    return names


def review_gameplay(package, records, catalog, args):
    slots, maximums, unresolved = installed_modifier_gameplay(package)
    if slots.keys() - records.keys():
        raise ValueError("Some gameplay modifier records have no matching English localization")
    website = site_names(catalog)
    print(f"Client slots verified: {len(slots)}/{len(records)} modifier names")
    print(f"Client maximum values verified: {len(maximums)}/{len(slots)} gameplay modifiers")
    print(f"Site coverage: {sum(records[key][0].casefold() in website for key in slots)}/{len(slots)} gameplay modifiers")
    updates = {}
    slot_changes = value_changes = 0
    for key, (name, _) in records.items():
        heading = website.get(name.casefold())
        if key not in slots:
            print(f"  Localization only: {name} [{key}]")
            if heading:
                print(f"  Review unverified site entry: {name}")
            continue
        if key in unresolved:
            print(f"  Unverified maximum: {name}: {unresolved[key]}")
        if not heading:
            print(f"  Missing from site: {name}")
            continue
        row = catalog[heading]
        if sorted(row["validSlots"]) != slots[key]:
            slot_changes += 1
            print(f"  Update slots: {name} -> {', '.join(slots[key])}")
            if args.apply_slots:
                updates.setdefault(heading, {})["validSlots"] = slots[key]
        if key in maximums and row["maxValue"] != maximums[key]:
            value_changes += 1
            old = row["maxValue"] if row["maxValue"] is not None else "unverified"
            print(f"  Update maximum: {name}: {old} -> {maximums[key]}")
            if args.apply_values:
                updates.setdefault(heading, {})["maxValue"] = maximums[key]
    print(f"Site slot differences: {slot_changes}")
    print(f"Site maximum differences: {value_changes}")
    if updates:
        apply_gameplay_updates(catalog, updates)


def apply_gameplay_updates(catalog, updates):
    source = REPO / "modifiers.json"
    generated = REPO / "_site/modifiers.json"
    if read_json(generated) != catalog:
        raise ValueError("Sync the generated modifier catalog to the source before applying gameplay changes")
    updated = {heading: {**row, **updates.get(heading, {})} for heading, row in catalog.items()}
    # Preserve the site's existing inline slot arrays and surrounding JSON layout.
    row_pattern = re.compile(r'(?m)^(\s*("(?:[^"\\]|\\.)*"):\s*\{\s*"validSlots":\s*)'
                             r'(\[[^\]]*\])(\s*,\s*"maxValue":\s*)'
                             r'("(?:[^"\\]|\\.)*"|null|-?[0-9]+(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)')

    def replace_row(match):
        changes = updates.get(json.loads(match[2]), {})
        slots = json.dumps(changes["validSlots"]) if "validSlots" in changes else match[3]
        maximum = json.dumps(changes["maxValue"]) if "maxValue" in changes else match[5]
        return match[1] + slots + match[4] + maximum

    text = row_pattern.sub(replace_row, source.read_text(encoding="utf-8-sig"))
    if json.loads(text) != updated:
        raise ValueError("Could not apply gameplay updates to the existing modifier JSON layout")
    replace_text(source, text)
    replace_text(generated, text)
    print("Updated the source and generated modifier catalogs.")


def review_modifiers(package, version, args):
    baseline_path = MAINTENANCE / "modifiers-baseline.json"
    baseline = read_json(baseline_path) if baseline_path.exists() else None
    previous = baseline["modifiers"] if baseline else {}
    records = installed_modifiers(package)
    current = {key: {"name": name, "effectSha256": hashlib.sha256(effect.encode("utf-8")).hexdigest()}
               for key, (name, effect) in records.items()}
    source = REPO / "modifiers.json"
    generated = REPO / "_site/modifiers.json"
    catalog = read_json(source)
    website = site_names(catalog)
    client_names = {entry["name"].casefold() for entry in current.values()}

    new = current.keys() - previous.keys()
    missing = previous.keys() - current.keys()
    changed = {key for key in current.keys() & previous.keys() if current[key] != previous[key]}
    site_only = website.keys() - client_names
    print(f"Installed client {version}: {len(current)} modifier names and descriptions")
    if baseline:
        print(f"Last reviewed client: {baseline['clientVersion']}")
    else:
        print("No recorded modifier baseline. Review this client to establish the first baseline.")
    print(f"Client changes: {len(new)} added, {len(changed)} changed, {len(missing)} absent")
    for key in sorted(new | changed):
        name, effect = records[key]
        status = "Added" if key in new else "Changed"
        if key in changed and previous[key]["name"] != name:
            name = f"{previous[key]['name']} -> {name}"
        print(f"  {status}: {name} [{key}]")
        if args.show_text:
            print(f"    {effect}")
    for key in sorted(missing):
        print(f"  Absent: {previous[key]['name']} [{key}]")
    for key in sorted(site_only):
        print(f"  Site-only: {website[key]}")
    if catalog != read_json(generated):
        print("The generated _site/modifiers.json differs from the source catalog.")

    if args.record and baseline and version_parts(version) < version_parts(baseline["clientVersion"]):
        raise ValueError("The installed client is older than the reviewed baseline")
    if not args.text_only:
        review_gameplay(package, records, catalog, args)

    if args.record:
        review = {"clientVersion": version, "modifiers": current}
        if review != baseline:
            replace_text(baseline_path, json.dumps(review, ensure_ascii=False, indent=2, sort_keys=True) + "\n")
            print("Recorded the reviewed modifier baseline.")
        else:
            print("The modifier baseline is already current.")


WEAPON_ROLL_FIELDS = {
    "damage": "damage per attack",
    "dps": "DPS",
    "critChance": "critical chance",
    "critDamage": "critical damage bonus",
    "headshotDamage": "headshot bonus",
}


def describe_weapon_changes(old, new):
    changes = []
    if old[0] != new[0]:
        changes.append(f"Type: {old[0]} -> {new[0]}")
    before, after = old[1], new[1]
    changed_fields = sorted(field for field in before.keys() | after.keys()
                            if field != "rolls" and before.get(field) != after.get(field))
    if changed_fields:
        changes.append(f"Weapon fields changed: {', '.join(changed_fields)}")
    old_rolls = {roll["quality"]: roll for roll in before["rolls"]}
    new_rolls = {roll["quality"]: roll for roll in after["rolls"]}
    for quality in dict.fromkeys([*old_rolls, *new_rolls]):
        if quality not in old_rolls or quality not in new_rolls:
            changes.append(f"{quality} rolls {'added' if quality in new_rolls else 'removed'}")
            continue
        for field, label in WEAPON_ROLL_FIELDS.items():
            earlier, later = old_rolls[quality].get(field), new_rolls[quality].get(field)
            if earlier != later:
                unit = "%" if field in ("critChance", "critDamage", "headshotDamage") else ""
                changes.append(f"{quality} {label}: {format_weapon_bounds(earlier, unit)}"
                               f" -> {format_weapon_bounds(later, unit)}")
    return changes


def format_weapon_bounds(bounds, unit):
    return f"{bounds[0]:g}{unit}-{bounds[1]:g}{unit}" if bounds is not None else "unavailable"


def review_weapon_sprites(data, pointers, entries, export):
    manifest_path = REPO / "_data/weapon_sprites.json"
    previous = read_json(manifest_path) if manifest_path.exists() else {}
    directory = REPO / "images/weapon-sprites"
    published = {image.stem: (image, hashlib.sha256(image.read_bytes()).hexdigest())
                 for image in directory.glob("*.webp")}
    sources, problems = read_sprite_sources(data, pointers)
    fingerprints = {key: source.fingerprint() for key, source in sources.items()}
    matched = 0
    for key in sorted(pointers):
        name = entries[key][1]["name"]
        record = previous.get(key)
        if key in problems:
            print(f"  Unverified sprite for {name}: {problems[key]}")
        elif record is None:
            print(f"  New inventory sprite: {name}")
        elif record["clientSha256"] != fingerprints[key]:
            print(f"  Client inventory sprite changed: {name}")
        elif key not in published:
            print(f"  Missing exported sprite: {name}")
        elif record["imageSha256"] != published[key][1]:
            print(f"  Exported sprite differs from its manifest: {name}")
        else:
            matched += 1
    for key in sorted((previous.keys() | published.keys()) - pointers.keys()):
        print(f"  Sprite has no active weapon: {key}")
    print(f"Weapon sprite exports match: {matched}/{len(pointers)}")
    if not export:
        return
    if problems:
        raise ValueError("Resolve the unverified active weapon sprites before exporting images")

    manifest = {}
    directory.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=directory.parent, prefix=".weapon-sprites-") as stage:
        stage = Path(stage)
        for key, source in sorted(sources.items()):
            try:
                encoded, (width, height) = render_sprite(source)
            except (ValueError, OSError) as error:
                raise ValueError(f"{entries[key][1]['name']}: {error}") from error
            image_hash = hashlib.sha256(encoded).hexdigest()
            manifest[key] = {"width": width, "height": height,
                             "clientSha256": fingerprints[key], "imageSha256": image_hash}
            _, old_hash = published.get(key, (None, None))
            if old_hash != image_hash:
                (stage / f"{key}.webp").write_bytes(encoded)
        for image in stage.iterdir():
            image.replace(directory / image.name)

    for key in previous.keys() - manifest.keys():
        if key in published and published[key][1] == previous[key]["imageSha256"]:
            published[key][0].unlink()
    if manifest != previous:
        replace_text(manifest_path, json.dumps(manifest, indent=2) + "\n")
    print(f"Exported {len(manifest)} weapon inventory sprites.")


def review_weapons(package, version, args):
    source = REPO / "_data/weapons.json"
    previous = read_json(source) if source.exists() else {"groups": []}
    current, unknown_types, sprites = installed_weapons(package, version)

    def entries(catalog):
        return {weapon["id"]: (group["name"], weapon)
                for group in catalog["groups"] for weapon in group["weapons"]}

    old, new = entries(previous), entries(current)
    print(f"Installed client {version}: {len(new)} active weapon records in {len(current['groups'])} types")
    if "clientVersion" in previous:
        print(f"Site catalog version: {previous['clientVersion']}")
    if version != WEAPONS_VERSION:
        print(f"Roll comparison uses the formulas verified in {WEAPONS_VERSION}. Review the new binary for formula changes.")
    old_types = {group["name"] for group in previous["groups"]}
    new_types = {group["name"] for group in current["groups"]}
    for action, types in (("Added", new_types - old_types), ("Removed", old_types - new_types)):
        print(f"{action} active weapon types: {len(types)}")
        for name in sorted(types):
            print(f"  {name}")
    if unknown_types:
        print(f"New client weapon tags that need a wiki type name: {', '.join(unknown_types)}")

    for action, keys in (
        ("Added", new.keys() - old.keys()),
        ("Absent", old.keys() - new.keys()),
        ("Changed", {key for key in old.keys() & new.keys() if old[key] != new[key]}),
    ):
        print(f"{action} weapon records: {len(keys)}")
        for key in sorted(keys):
            group, weapon = new.get(key) or old[key]
            print(f"  {weapon['name']} ({group})")
            if action == "Changed":
                for change in describe_weapon_changes(old[key], new[key]):
                    print(f"    {change}")
    if args.export:
        if unknown_types:
            raise ValueError("Add verified names for the new active weapon tags before exporting")
        if version != WEAPONS_VERSION:
            raise ValueError(f"Verify the weapon roll formulas on client {version} before exporting")
    review_weapon_sprites(package / "PersistOnlineClient_Data", sprites, new, args.export_sprites)
    if args.export:
        replace_text(source, json.dumps(current, ensure_ascii=False, indent=2) + "\n")
        print("Updated the site's weapon catalog.")


def review_enemies(package, version, args):
    source = REPO / "_data/enemies.json"
    manifest_path = REPO / "_data/enemy_art.json"
    art_dir = REPO / "images/enemies"
    previous = read_json(source) if source.exists() else {}
    current, artwork = installed_enemies(package, version)

    def entries(catalog):
        return {entry["id"]: entry for group in catalog.get("groups", []) for entry in group["entries"]}

    old, new = entries(previous), entries(current)
    print(f"Installed client {version}: {len(new)} enemy entries")
    for group in current["groups"]:
        linked = sum(entry["availability"] == "ring" for entry in group["entries"])
        print(f"  {group['name']}: {linked}/{len(group['entries'])} with a positive-weight ring link")
    for action, keys in (
        ("Added", new.keys() - old.keys()),
        ("Absent", old.keys() - new.keys()),
        ("Changed", {key for key in old.keys() & new.keys() if old[key] != new[key]}),
    ):
        print(f"{action} enemy entries: {len(keys)}")
        for key in sorted(keys):
            entry = new.get(key) or old[key]
            if action == "Changed":
                fields = ", ".join(field for field in entry if entry[field] != old[key].get(field))
                print(f"  {entry['name']} ({fields})")
            else:
                print(f"  {entry['name']}")
    if version != ENEMIES_VERSION:
        print(f"Review the enemy layouts against this build. The reader was verified on {ENEMIES_VERSION}.")
    if args.export or args.export_art:
        if version != ENEMIES_VERSION:
            raise ValueError(f"Verify the enemy layouts on client {version} before exporting")
    manifest = read_json(manifest_path) if manifest_path.exists() else {}
    if args.export_art:
        from persist_enemy_art import export_enemy_art

        updated, unresolved = export_enemy_art(package, current["groups"], artwork, art_dir)
        updated = {"clientVersion": version, **updated}
        if updated != manifest:
            manifest = updated
            replace_text(manifest_path, json.dumps(manifest, indent=2) + "\n")
        print(f"Rendered {len(manifest['entries'])} enemy entries with individual art.")
        if unresolved:
            print(f"Individual art unavailable for: {', '.join(unresolved)}")
    if not manifest or manifest.get("clientVersion") != version:
        print("Review the artwork against this build.")
    if manifest:
        files = {"navigation.webp"}
        for field in ("entries", "categoryIcons", "factionIcons"):
            files.update(manifest.get(field, {}).values())
        missing = sorted(file for file in files if not (art_dir / file).is_file())
        if missing:
            raise ValueError(f"Missing enemy artwork: {', '.join(missing)}")
        print(f"Artwork files present: {len(files)}")
    if args.export:
        if current != previous:
            groups = []
            for group in current["groups"]:
                group_body = ",\n".join(f"        {json.dumps(entry, ensure_ascii=False)}"
                                         for entry in group["entries"])
                groups.append(f'    {{\n      "id": "{group["id"]}", "name": "{group["name"]}",\n'
                              f'      "entries": [\n{group_body}\n      ]\n    }}')
            content = ",\n".join(groups)
            replace_text(source, f'{{\n  "clientVersion": "{version}",\n  "groups": [\n{content}\n  ]\n}}\n')
            print("Updated the enemy catalog.")


def review_effects(package, version, args):
    source = REPO / "_data/effects.json"
    artwork = REPO / "images/effects" / EFFECT_ATLAS
    expected = read_json(source) if source.exists() else {}
    skill_catalog = read_json(REPO / "_data/skill_trees.json")
    skill_tooltips = read_json(REPO / "_data/skill_tooltips.json")["skills"]
    current, images = installed_effects(package, version, skill_catalog, skill_tooltips, render=args.export)
    if images:
        current["art"]["webHash"] = hashlib.sha256(images[EFFECT_ATLAS]).hexdigest()

    def entries(catalog):
        return {entry["id"]: {key: value for key, value in entry.items() if key != "icon"}
                for entry in catalog.get("effects", [])}

    rows = current["effects"]
    old, new = entries(expected), entries(current)
    print(f"Installed client {version}: {len(rows)} effects, {current['art']['count']} distinct icons")
    for action, differences in (
        ("Added", new.keys() - old.keys()),
        ("Absent", old.keys() - new.keys()),
        ("Changed", {key for key in old.keys() & new.keys() if old[key] != new[key]}),
    ):
        print(f"{action} effects: {len(differences)}")
        if expected and differences:
            print("  " + ", ".join(sorted(differences)))
    print(f"Effects without a client sprite: {sum('icon' not in row for row in rows)}")
    print(f"Effects without a resolved explanation or related skill tooltip: "
          f"{sum(not (row['description'] or row.get('skillDescription')) for row in rows)}")
    recorded_art = expected.get("art", {})
    if recorded_art.get("sourceHash") != current["art"]["sourceHash"]:
        print("Client icon sources differ from the catalog.")
    if artwork.is_file() and hashlib.sha256(artwork.read_bytes()).hexdigest() == recorded_art.get("webHash"):
        print("The web icon atlas matches the catalog.")
    elif not args.export:
        print("The web icon atlas is missing or differs from the catalog.")

    if args.export:
        artwork.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=artwork.parent) as temp_dir:
            for name, image in images.items():
                candidate = Path(temp_dir) / name
                candidate.write_bytes(image)
                candidate.replace(artwork.parent / name)
        header = json.dumps({key: value for key, value in current.items() if key != "effects"}, indent=2)
        body = ",\n".join(f"    {json.dumps(row, ensure_ascii=False)}" for row in rows)
        replace_text(source, header[:-2] + ',\n  "effects": [\n' + body + "\n  ]\n}\n")
        print("Updated the effect catalog and icon atlas.")


def review_cooking(package, version, args):
    source = REPO / "_data/cooking.json"
    artwork = REPO / "images" / COOKING_ATLAS
    expected = read_json(source) if source.exists() else {}
    current, image = installed_cooking(package, version, read_json(REPO / "_data/effects.json"), render=args.export)
    print(f"Installed client {version}: {len(current['recipes'])} cooking recipes, "
          f"{len(current['buffs'])} food buffs ({sum(len(group['tiers']) for group in current['buffs'])} tiers), "
          f"{current['art']['count']} recipe icons")
    for label in ("recipes", "buffs"):
        old = {row["id"]: row for row in expected.get(label, [])}
        new = {row["id"]: row for row in current[label]}
        for action, ids in (
            ("Added", new.keys() - old.keys()),
            ("Absent", old.keys() - new.keys()),
            ("Changed", {key for key in old.keys() & new.keys() if old[key] != new[key]}),
        ):
            print(f"{action} {label}: {len(ids)}")
            if expected and ids:
                print("  " + ", ".join(sorted(ids)))
        if old.keys() == new.keys() and list(old) != list(new):
            print(f"The ordering of {label} differs from the catalog.")
    recorded_art = expected.get("art", {})
    if recorded_art.get("sourceHash") != current["art"]["sourceHash"]:
        print("Client recipe icon sources differ from the catalog.")
    if artwork.is_file() and hashlib.sha256(artwork.read_bytes()).hexdigest() == recorded_art.get("webHash"):
        print("The web recipe icon atlas matches the catalog.")
    elif not args.export:
        print("The web recipe icon atlas is missing or differs from the catalog.")
    if args.export:
        current["art"]["webHash"] = hashlib.sha256(image).hexdigest()
        with tempfile.TemporaryDirectory(dir=artwork.parent) as temp_dir:
            candidate = Path(temp_dir) / artwork.name
            candidate.write_bytes(image)
            candidate.replace(artwork)
        header = json.dumps({key: current[key] for key in ("clientVersion", "art")}, indent=2)
        sections = []
        for label in ("buffs", "recipes"):
            rows = ",\n".join(f"    {json.dumps(row, ensure_ascii=False)}" for row in current[label])
            sections.append(f'  "{label}": [\n{rows}\n  ]')
        replace_text(source, header[:-2] + ",\n" + ",\n".join(sections) + "\n}\n")
        print("Updated the cooking catalog and recipe icon atlas.")


def review_skills(package, version, args):
    source = REPO / "_data/skill_trees.json"
    previous = read_json(source) if source.exists() else {}
    current = installed_skills(package, version)

    def tree_index(catalog):
        return {tree["id"]: (category["id"], tree)
                for category in catalog.get("categories", []) for tree in category["trees"]}

    old, new = tree_index(previous), tree_index(current)
    trees = [tree for _, tree in new.values()]
    active = [skill for tree in trees for skill in [*tree["actives"], tree["ultimate"]]]
    nodes = [*active, *(node for tree in trees for node in tree["passives"]),
             *(node for skill in active for field in ("enhancers", "specializations") for node in skill.get(field, []))]
    print(f"Installed client {version}: {len(trees)} skill trees, {len(nodes)} skill nodes")
    professions = [tree["name"] for category, tree in new.values() if category == "profession"]
    print(f"Professions ({len(professions)}): {', '.join(professions)}")
    print(f"Description templates found: {sum(bool(node['descriptionTemplates']) for node in nodes)}/{len(nodes)} nodes")
    for field in ("staminaCost", "cooldownSeconds"):
        tables = [skill[field] for skill in active if skill[field] is not None]
        custom = sum(table["customHandling"] for table in tables)
        print(f"{field} tables: {len(tables)}/{len(active)} abilities ({custom} with custom handling)")
    if previous:
        print(f"Site catalog version: {previous['clientVersion']}")
        for action, keys in (
            ("Added", new.keys() - old.keys()),
            ("Absent", old.keys() - new.keys()),
            ("Changed", {key for key in old.keys() & new.keys() if old[key] != new[key]}),
        ):
            print(f"{action} trees: {len(keys)}")
            for key in sorted(keys):
                print(f"  {(new.get(key) or old[key])[1]['name']}")
        old_curves, new_curves = previous["xpCurves"], current["xpCurves"]
        changed_curves = sorted(key for key in old_curves.keys() | new_curves.keys()
                                if old_curves.get(key) != new_curves.get(key))
        print(f"Changed XP curves: {len(changed_curves)}")
        for key in changed_curves:
            print(f"  {key}")
    if version != SKILLS_VERSION:
        print(f"Review the skill reader against this build. The layouts were verified on {SKILLS_VERSION}.")
    if args.export or args.export_icons or args.export_tooltips:
        if version != SKILLS_VERSION:
            raise ValueError(f"Verify the skill layouts on client {version} before exporting")
    if args.export_icons:
        from persist_skill_icons import export_skill_icons
        export_skill_icons(package, current, REPO)
    if version == SKILLS_VERSION:
        from persist_skill_tooltips import installed_skill_tooltips
        tooltip_source = REPO / "_data/skill_tooltips.json"
        tooltips, unresolved = installed_skill_tooltips(package, current)
        total = len(tooltips["skills"])
        described = sum(bool(tooltip["lines"]) for tooltip in tooltips["skills"].values())
        print(f"Client tooltips: {described}/{total} with descriptions, {len(unresolved)} with unresolved effects")
        previous_tooltips = read_json(tooltip_source) if tooltip_source.exists() else {}
        print("Site tooltips match the client export." if previous_tooltips == tooltips
              else "Site tooltips differ from the client export.")
        if args.export_tooltips:
            entries = ",\n".join(
                f"    {json.dumps(key)}: {json.dumps(value, ensure_ascii=False, separators=(',', ':'))}"
                for key, value in tooltips["skills"].items()
            )
            result = f'{{\n  "clientVersion": "{version}",\n  "skills": {{\n{entries}\n  }}\n}}\n'
            if not tooltip_source.exists() or tooltip_source.read_text(encoding="utf-8") != result:
                replace_text(tooltip_source, result)
                print("Updated the site's skill tooltips.")
    if args.export:
        if current == previous:
            print("The skill tree catalog is already current.")
        else:
            replace_text(source, json.dumps(current, ensure_ascii=False, indent=2) + "\n")
            print("Updated the skill tree catalog.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    checks = parser.add_subparsers(dest="check", required=True)
    modifiers = checks.add_parser("modifiers", help="compare modifier names, effects, item slots and maximum values")
    modifiers.set_defaults(run=review_modifiers)
    modifiers.add_argument("--client-root", type=Path, default=DEFAULT_INSTALL,
                           help="install folder or packages/Persist folder")
    modifiers.add_argument("--show-text", action="store_true", help="show current client text for added or changed entries")
    slot_mode = modifiers.add_mutually_exclusive_group()
    slot_mode.add_argument("--apply-slots", action="store_true", help="sync item slots for matching site modifiers")
    slot_mode.add_argument("--text-only", action="store_true", help="review names and effects without reading gameplay data")
    modifiers.add_argument("--apply-values", action="store_true", help="sync verified maximum values for matching site modifiers")
    modifiers.add_argument("--record", action="store_true", help="record the baseline after reviewing the site updates")
    world_map = checks.add_parser("map", help="compare the client map with the web export")
    world_map.set_defaults(run=review_map)
    world_map.add_argument("--client-root", type=Path, default=DEFAULT_INSTALL,
                           help="install folder or packages/Persist folder")
    world_map.add_argument("--export", action="store_true", help="export the map overview and detail tiles")
    weapons = checks.add_parser("weapons", help="compare the client weapon prototypes, rolls and sprites with the wiki")
    weapons.set_defaults(run=review_weapons)
    weapons.add_argument("--client-root", type=Path, default=DEFAULT_INSTALL,
                         help="install folder or packages/Persist folder")
    weapons.add_argument("--export", action="store_true", help="write the verified weapon catalog")
    weapons.add_argument("--export-sprites", action="store_true", help="render the active inventory sprites as WebP")
    enemies = checks.add_parser("enemies", help="compare enemy prototypes and encounter rings with the wiki")
    enemies.set_defaults(run=review_enemies)
    enemies.add_argument("--client-root", type=Path, default=DEFAULT_INSTALL,
                         help="install folder or packages/Persist folder")
    enemies.add_argument("--export", action="store_true", help="write the verified enemy catalog")
    enemies.add_argument("--export-art", action="store_true", help="render small previews from the client models")
    effects = checks.add_parser("effects", help="compare effect tooltips, types and icons with the reference")
    effects.set_defaults(run=review_effects)
    effects.add_argument("--client-root", type=Path, default=DEFAULT_INSTALL,
                         help="install folder or packages/Persist folder")
    effects.add_argument("--export", action="store_true", help="write the effect catalog and render icons with FFmpeg")
    cooking = checks.add_parser("cooking", help="compare cooking ingredients, outcomes and food buffs with the wiki")
    cooking.set_defaults(run=review_cooking)
    cooking.add_argument("--client-root", type=Path, default=DEFAULT_INSTALL,
                         help="install folder or packages/Persist folder")
    cooking.add_argument("--export", action="store_true", help="write the verified cooking catalog and render icons with FFmpeg")
    skills = checks.add_parser("skills", help="compare character skill trees and rank tables with the planner data")
    skills.set_defaults(run=review_skills)
    skills.add_argument("--client-root", type=Path, default=DEFAULT_INSTALL,
                        help="install folder or packages/Persist folder")
    skills.add_argument("--export", action="store_true", help="write the skill tree catalog")
    skills.add_argument("--export-icons", action="store_true", help="export the client skill artwork using FFmpeg")
    skills.add_argument("--export-tooltips", action="store_true", help="write the client tooltip descriptions and rank values")
    args = parser.parse_args()
    if args.check == "modifiers" and args.text_only and args.apply_values:
        parser.error("--apply-values requires the gameplay review")

    # Keep console output usable with Windows shells that default to a legacy code page.
    sys.stdout.reconfigure(errors="backslashreplace")
    try:
        package = args.client_root.expanduser()
        if (package / "packages/Persist").is_dir():
            package /= "packages/Persist"
        version = read_json(package / "package.json").get("version")
        version_parts(version)
        args.run(package, version, args)
    except OSError as error:
        path_label = Path(error.filename).name if error.filename else "file"
        parser.exit(2, f"Patch review failed: {error.strerror or 'I/O error'} ({path_label})\n")
    except (ValueError, KeyError, TypeError, IndexError, struct.error) as error:
        parser.exit(2, f"Patch review failed: {error}\n")


if __name__ == "__main__":
    main()
