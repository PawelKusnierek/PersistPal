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

from persist_localization import read_table
from persist_mod_slots import installed_modifier_gameplay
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
