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


def write_baseline(path, data):
    contents = json.dumps(data, ensure_ascii=False, indent=2, sort_keys=True) + "\n"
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
        names[match[1].casefold()] = match[1]
    return names


def review_modifiers(package, version, args):
    baseline_path = MAINTENANCE / "modifiers-baseline.json"
    baseline = read_json(baseline_path) if baseline_path.exists() else None
    previous = baseline["modifiers"] if baseline else {}
    records = installed_modifiers(package)
    current = {key: {"name": name, "effectSha256": hashlib.sha256(effect.encode("utf-8")).hexdigest()}
               for key, (name, effect) in records.items()}
    catalog = read_json(REPO / "modifiers.json")
    website = site_names(catalog)
    client_names = {entry["name"].casefold() for entry in current.values()}

    new = current.keys() - previous.keys()
    missing = previous.keys() - current.keys()
    changed = {key for key in current.keys() & previous.keys() if current[key] != previous[key]}
    missing_from_site = client_names - website.keys()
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
    print(f"Site coverage: {len(client_names & website.keys())}/{len(client_names)} client names")
    for name in sorted(name for name, _ in records.values() if name.casefold() in missing_from_site):
        print(f"  Missing from site: {name}")
    for key in sorted(site_only):
        print(f"  Site-only: {website[key]}")
    if catalog != read_json(REPO / "_site/modifiers.json"):
        print("The generated _site/modifiers.json differs from the source catalog.")

    if args.record:
        if baseline and version_parts(version) < version_parts(baseline["clientVersion"]):
            raise ValueError("The installed client is older than the reviewed baseline")
        review = {"clientVersion": version, "modifiers": current}
        if review != baseline:
            write_baseline(baseline_path, review)
            print("Recorded the reviewed modifier baseline.")
        else:
            print("The modifier baseline is already current.")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    checks = parser.add_subparsers(dest="check", required=True)
    modifiers = checks.add_parser("modifiers", help="compare the modifier localization tables")
    modifiers.set_defaults(run=review_modifiers)
    modifiers.add_argument("--client-root", type=Path, default=DEFAULT_INSTALL,
                           help="install folder or packages/Persist folder")
    modifiers.add_argument("--show-text", action="store_true", help="show current client text for added or changed entries")
    modifiers.add_argument("--record", action="store_true", help="record the baseline after reviewing the site updates")
    args = parser.parse_args()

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
