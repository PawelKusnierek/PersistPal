"""Read the Windows client's weapon prototypes and calculate tooltip roll envelopes."""

import io
import math
import mmap
import re
import struct
from collections import defaultdict

from persist_localization import aligned_string, read_exact, read_table, serialized_objects, unpack
from persist_mod_slots import modifier_script_file


VERIFIED_VERSION = "0.7.0.12"
QUALITIES = ("Poor", "Common", "Good", "Remarkable", "Excellent", "Superior")
# The entries are the per-step multipliers, applied cumulatively from Common.
DAMAGE_STEPS = (1, 1.4, 1.5, 1.5, 1.5, 1.5)
NOT_IN_GAME = 0x20
UNPUBLISHED_TYPES = {"MeleeTag"}  # Other melee weapons currently have no drops.
GROUPS = {
    "AssaultRifleTag": "Assault rifles",
    "AxeTag": "Axes",
    "HammerTag": "Hammers",
    "KnifeTag": "Knives",
    "MachineGunTag": "Machine guns",
    "MeleeTag": "Other melee weapons",
    "PistolTag": "Pistols",
    "RangedTag": "Other ranged weapons",
    "RifleTag": "Rifles",
    "RevolverTag": "Revolvers",
    "ShotgunTag": "Shotguns",
    "SubMachineGunTag": "Submachine guns",
    "SwordTag": "Swords",
}


def localization(data):
    bundles = data / "StreamingAssets/aa/StandaloneWindows64"
    ids = read_table(bundles / "localization-assets-shared_assets_all.bundle", "items")
    english = read_table(bundles / "localization-string-tables-english(en)_assets_all.bundle", "items", "en")
    return english, {key: english[entry] for entry, key in ids.items() if entry in english}


def localized_item_string(reader, english, by_key):
    fallback, server_key, table = (aligned_string(reader) for _ in range(3))
    entry, = unpack(reader, "<q")
    key = aligned_string(reader)
    read_exact(reader, 12)  # LocalizedString arguments and managed reference
    if table not in ("", "items") and not table.startswith("GUID:"):
        raise ValueError(f"Unexpected item localization table {table!r}")
    return (english.get(entry) or by_key.get(key) or by_key.get(server_key) or fallback).strip()


def asset_records(data):
    wanted = {"Weapon", "WeaponTag", "WeaponRange", "Ammo"}
    script_ids = {}
    with (data / "globalgamemanagers.assets").open("rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as scripts:
        for path_id, offset, size in serialized_objects(scripts, class_id=115):
            name = aligned_string(io.BytesIO(scripts[offset:offset + size]))
            if name in wanted:
                script_ids[path_id] = name
    if set(script_ids.values()) != wanted or len(script_ids) != len(wanted):
        raise ValueError("Could not uniquely resolve the weapon resource scripts")

    records = defaultdict(dict)
    with (data / "resources.assets").open("rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as assets:
        script_file, _ = modifier_script_file(assets)
        for path_id, offset, size in serialized_objects(assets, class_id=114):
            if size < 32:
                continue
            file_id, script_id = struct.unpack_from("<iq", assets, offset + 16)
            if file_id == script_file and script_id in script_ids:
                reader = io.BytesIO(assets[offset + 28:offset + size])
                label = aligned_string(reader)
                records[script_ids[script_id]][path_id] = (label, reader.read())
    if records.keys() != wanted:
        raise ValueError("One or more weapon resource types have no records")
    return records


def weapon_tag_array(payload, tag_ids):
    """Anchor the fixed combat fields to the following array of local WeaponTag pointers."""
    starts = set()
    for path in tag_ids:
        for pointer in re.finditer(re.escape(struct.pack("<iq", 0, path)), payload):
            offset = pointer.start() - 4
            if offset < 232 or offset % 4:
                continue
            count, = struct.unpack_from("<i", payload, offset)
            if 1 <= count <= len(tag_ids) and offset + 4 + 12 * count <= len(payload):
                pointers = list(struct.iter_unpack("<iq", payload[offset + 4:offset + 4 + 12 * count]))
                if all(file_id == 0 and pointer_id in tag_ids for file_id, pointer_id in pointers):
                    tags = tuple(tag_ids[pointer_id][0] for _, pointer_id in pointers)
                    if ("MeleeTag" in tags) != ("RangedTag" in tags):
                        starts.add((offset, tags))
    if len(starts) != 1:
        raise ValueError("Could not uniquely resolve the weapon tags")
    return starts.pop()


def local_pointer(payload, offset, records):
    file_id, path = struct.unpack_from("<iq", payload, offset)
    if file_id != 0 or (path and path not in records):
        raise ValueError("Unexpected weapon resource pointer")
    return records.get(path)


def stats_for_quality(base, quality, improvised, interval):
    """Use the full normalized roll interval for one item quality."""
    damage, chance, critical_damage, headshot_damage = base
    steps = math.prod(DAMAGE_STEPS[:quality + 1])
    spread = 0.1 if quality == 0 else 0.2
    if improvised:
        steps *= 0.85
    minimum = 0.25 + quality * 0.15
    maximum = minimum + 0.75
    damage_bounds = (damage * steps * (1 - spread), damage * steps * (1 + spread))
    return {
        "damage": [round(value, 3) for value in damage_bounds],
        "dps": [round(value / interval, 3) for value in damage_bounds],
        "critChance": [round(chance * minimum * 100, 3), round(chance * maximum * 100, 3)],
        "critDamage": [round(critical_damage * minimum * 100, 3), round(critical_damage * maximum * 100, 3)],
        "headshotDamage": [round(headshot_damage * minimum * 100, 3), round(headshot_damage * maximum * 100, 3)]
                          if headshot_damage is not None else None,
    }


def slug(value):
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")


def read_weapon(label, payload, records, ammo, english, by_key):
    if label == "Punch":
        return None

    reader = io.BytesIO(payload)
    item_type, = unpack(reader, "<i")
    name = localized_item_string(reader, english, by_key) or label
    localized_item_string(reader, english, by_key)  # Description
    flags, = unpack(reader, "<I")
    if flags & NOT_IN_GAME:
        return None

    offset, tags = weapon_tag_array(payload, records["WeaponTag"])
    melee = "MeleeTag" in tags
    subtype = set(tags) - {"MeleeTag", "RangedTag"}
    if item_type != 0 or len(subtype) > 1:
        raise ValueError(f"Unexpected weapon type or tags: {', '.join(tags)}")
    type_tag = next(iter(subtype), "MeleeTag" if melee else "RangedTag")
    if type_tag in UNPUBLISHED_TYPES:
        return None

    keyword_count, = unpack(reader, "<I")
    if reader.tell() + keyword_count * 12 + 16 > offset - 232:
        raise ValueError("Unexpected item keywords or inventory sprite pointer")
    read_exact(reader, keyword_count * 12 + 4)  # Keyword pointers and equipment slot
    sprite = unpack(reader, "<iq")

    improvised, = struct.unpack_from("<i", payload, offset - 224)
    magazine, reload, damage, has_damage_graph = struct.unpack_from("<iffI", payload, offset - 200)
    chance, crit_damage, headshot, _, interval = struct.unpack_from("<5f", payload, offset - 100)
    limit_targets, target_count = struct.unpack_from("<2I", payload, offset - 20)
    ammo_name = local_pointer(payload, offset - 212, ammo)
    weapon_range = local_pointer(payload, offset - 64, records["WeaponRange"])
    if (offset - 232 < reader.tell() or improvised not in (0, 1) or has_damage_graph != 0
            or limit_targets not in (0, 1) or not 0 <= magazine < 1000
            or not all(math.isfinite(value) and 0 <= value < 10000
                       for value in (reload, damage, chance, crit_damage, headshot, interval))
            or interval <= 0):
        raise ValueError("Unexpected values or custom damage graph in the combat fields")
    base = (damage, chance, crit_damage, None if melee else headshot)
    allowed_qualities = (1,) if improvised else range(len(QUALITIES))
    weapon = {
        "id": slug(name),
        "name": name,
        "improvised": bool(improvised),
        "baseDamage": round(damage, 3),
        "attackSpeed": round(1 / interval, 3) if melee else None,
        "fireRate": round(60 / interval) if not melee else None,
        "range": aligned_string(io.BytesIO(weapon_range[1])) if weapon_range else None,
        "ammo": ammo_name,
        "magazine": magazine if not melee and magazine else None,
        "reload": round(reload, 3) if not melee and reload else None,
        "targets": target_count if melee and limit_targets else None,
        "rolls": [
            {"quality": QUALITIES[quality], "key": QUALITIES[quality].lower(),
             **stats_for_quality(base, quality, improvised, interval)}
            for quality in allowed_qualities
        ],
    }
    return type_tag, weapon, sprite


def installed_weapons(package, version):
    data = package / "PersistOnlineClient_Data"
    records = asset_records(data)
    english, by_key = localization(data)
    ammo = {}
    for path_id, (_, payload) in records["Ammo"].items():
        reader = io.BytesIO(payload)
        read_exact(reader, 4)  # Item type
        ammo[path_id] = localized_item_string(reader, english, by_key)
    groups = defaultdict(list)
    ids = set()
    sprites = {}
    for label, payload in records["Weapon"].values():
        try:
            entry = read_weapon(label, payload, records, ammo, english, by_key)
        except (ValueError, KeyError, struct.error) as error:
            raise ValueError(f"Weapon {label}: {error}") from error
        if entry is None:
            continue
        type_tag, weapon, sprite = entry
        if not weapon["id"] or weapon["id"] in ids:
            raise ValueError(f"Missing or duplicate weapon anchor for {label}")
        ids.add(weapon["id"])
        sprites[weapon["id"]] = sprite
        groups[type_tag].append(weapon)
    if not groups:
        raise ValueError("No active equipment weapons found")
    published_groups = [
        {"name": GROUPS.get(tag, tag), "id": slug(GROUPS.get(tag, tag)),
         "weapons": sorted(weapons, key=lambda row: row["name"].casefold())}
        for tag, weapons in groups.items()
    ]
    catalog = {
        "clientVersion": version,
        "groups": sorted(published_groups, key=lambda group: group["name"].casefold()),
    }
    return catalog, sorted(groups.keys() - GROUPS.keys()), sprites
