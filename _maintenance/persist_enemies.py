"""Read enemy prototypes and encounter tables from the installed Windows client."""

import io
import json
import mmap
import re
import struct
from collections import defaultdict
from dataclasses import dataclass
from functools import lru_cache

from persist_localization import aligned_string, read_exact, read_table, serialized_object_table, serialized_objects, unpack
from persist_mod_slots import modifier_script_file
from persist_world_map import read_assets


VERIFIED_VERSION = "0.7.0.12"
CATEGORIES = {1: "Zombies", 2: "Animals", 3: "Mutants", 4: "Mutants"}
NAMED_ELITES = "Named Elites"
GROUPS = ("Zombies", "Mutants", "Animals", "NPCs", NAMED_ELITES)
EXCLUDED_ENEMY_IDS = {"zombies-mr-snoops-better-half"}
NON_ENEMY_FACTIONS = {"The Enclave", "Survivors"}
GRADES = ("Standard", "Elite", "Boss")
RING = re.compile(r"(?:^|[_ ])R(\d+)(?=[_ ]|$)", re.I)
ATTACK_STATE = re.compile(rb"Actions UpperBody\.\w+?_Attack_([A-Za-z0-9]+)")
ELEMENTS = ("Acid", "Fire", "Lightning", "Radiation")
SCRIPTS = {
    "Enemy", "EnemyArchetype", "EnemyGroup", "EnemyGroupTableSpec", "NPC", "NPCGroup",
    "NPCGroupTableSpec", "Faction", "Weapon", "Effect", "EntityAttack", "Monsterhome", "NPCHome",
}


@dataclass(frozen=True)
class Prototype:
    asset: str
    category: str
    name: str
    grade: str
    portrait: int = 0
    model: int = 0
    archetype: str = ""
    faction: str = ""
    title: str = ""
    health: int = 0
    xp: int = 0
    weapons: tuple = ()
    passive: tuple = ()
    abilities: tuple = ()
    skinning: bool = False
    aggressive: bool = False


def local_pointer(stream):
    file_id, path_id = unpack(stream, "<iq")
    if file_id != 0:
        raise ValueError("An enemy asset pointer references another file")
    return path_id


def localized(stream, tables):
    label, table = aligned_string(stream), aligned_string(stream)
    entry_id, = unpack(stream, "<q")
    key = aligned_string(stream)
    read_exact(stream, 12)  # Unity localization arguments and managed reference header
    if entry_id in tables.get(table, {}):
        return tables[table][entry_id]
    return tables.get(table, {}).get(key or label, "")


def tables_for(data):
    bundles = data / "StreamingAssets/aa/StandaloneWindows64"
    shared = bundles / "localization-assets-shared_assets_all.bundle"
    english = bundles / "localization-string-tables-english(en)_assets_all.bundle"
    tables = {}
    for collection in ("enemy", "npc", "items", "effect"):
        keys = read_table(shared, collection)
        values = read_table(english, collection, "en")
        tables[collection] = {key: values[entry].strip()
                              for entry, name in keys.items() if entry in values
                              for key in (entry, name)}
    return tables


def records_in(data, assets):
    with (data / "globalgamemanagers.assets").open("rb") as file, mmap.mmap(
        file.fileno(), 0, access=mmap.ACCESS_READ
    ) as scripts:
        wanted = {}
        for path_id, offset, size in serialized_objects(scripts, 115):
            length, = struct.unpack_from("<I", scripts, offset)
            if length <= min(32, size - 4):
                name = scripts[offset + 4:offset + 4 + length].decode("utf-8")
                if name in SCRIPTS:
                    wanted[path_id] = name
    if set(wanted.values()) != SCRIPTS:
        raise ValueError("Missing Unity scripts required for the enemy catalog")
    script_file, _ = modifier_script_file(assets)
    records = defaultdict(dict)
    for path_id, offset, size in serialized_objects(assets, 114):
        if size < 32:
            continue
        file_id, script_id = struct.unpack_from("<iq", assets, offset + 16)
        kind = wanted.get(script_id)
        if file_id == script_file and kind:
            stream = io.BytesIO(assets[offset + 28:offset + size])
            name = aligned_string(stream)
            if kind in {"Monsterhome", "NPCHome"}:
                game_object, = struct.unpack_from("<q", assets, offset + 4)
                if game_object and assets[offset + 12] == 1:
                    records[kind][path_id] = (game_object, stream.read())
            elif name:
                records[kind][path_id] = (name, stream.read())
    return records


def encounter_links(records, prefix):
    """Follow positive-weight and disabled encounter links independently."""
    links = defaultdict(list)
    for table, content in records[f"{prefix}GroupTableSpec"].values():
        ring_match = RING.search(table)
        groups = io.BytesIO(content)
        count, = unpack(groups, "<I")
        if len(content) != 4 + 16 * count:
            raise ValueError(f"Unknown encounter table layout for {table}")
        for _ in range(count):
            group_id = local_pointer(groups)
            probability, = unpack(groups, "<f")
            if not group_id:
                continue
            group_name, group_data = records[f"{prefix}Group"][group_id]
            group = io.BytesIO(group_data)
            members, = unpack(group, "<I")
            pointers = [local_pointer(group) for _ in range(members)]
            weights, = unpack(group, "<I")
            if members != weights or len(group_data) != 8 + 16 * members:
                raise ValueError(f"Unknown enemy group layout for {group_name}")
            for pointer, weight in zip(pointers, unpack(group, f"<{weights}f")):
                if pointer:
                    links[pointer].append((
                        int(ring_match[1]) if ring_match else None,
                        probability > 0 and weight > 0, table,
                    ))
    return links


def passive_effects(stream, effect_names):
    count, = unpack(stream, "<I")
    passive = []
    for _ in range(count):
        skill = local_pointer(stream)
        if skill:
            passive.append(effect_names[skill])
    return tuple(passive)


def animal_attacks(controller):
    return tuple(sorted({re.sub(r"(?<!^)(?=[A-Z])", " ", name.decode())
                         for name in ATTACK_STATE.findall(controller)}))


def attack_commands(records):
    attacks = defaultdict(list)
    pattern = re.compile(r"EnemyAttack_((?:Mutant|Other)_[A-Za-z]+)_(\w+)\.(?:Attack|Animation)Command")
    for name, _ in records["EntityAttack"].values():
        match = pattern.fullmatch(name)
        if match:
            family, command = match.groups()
            label = re.sub(r"(?<!^)(?=[A-Z])", " ", command.replace("_", " ")).replace("  ", " ")
            attacks[family].append(label)
    return attacks


def spawn_areas(data, assets, records):
    """Resolve named map areas from the ancestors of configured spawn prefabs."""
    layout, _, _ = read_assets(data)
    map_names = {}
    for zone in json.loads(layout)["zones"]:
        for label in [zone["name"], *zone["scripts"]]:
            map_names[slug(label).replace("-", "")] = zone["name"]
    _, classes, data_start, object_start, count = serialized_object_table(assets)

    def object_data(path):
        if not 0 < path <= count:
            raise ValueError(f"Unknown spawn hierarchy pointer {path}")
        ident, offset, size, kind = struct.unpack_from("<qQII", assets, object_start + 24 * (path - 1))
        if ident != path:
            raise ValueError("The spawn hierarchy object table is no longer sequential")
        return classes[kind], assets[data_start + offset:data_start + offset + size]

    def game_object(path):
        kind, raw = object_data(path)
        if kind != 1 or len(raw) < 21:
            raise ValueError("Expected a GameObject in the spawn hierarchy")
        stream = io.BytesIO(raw)
        count, = unpack(stream, "<I")
        components = [local_pointer(stream) for _ in range(count)]
        read_exact(stream, 4)  # Layer
        name = aligned_string(stream)
        return name, bool(raw[-1]), components

    @lru_cache(maxsize=None)
    def context(transform):
        kind, raw = object_data(transform)
        if kind != 4:
            raise ValueError("Expected a Transform in the spawn hierarchy")
        game_object_id, = struct.unpack_from("<q", raw, 4)
        child_count, = struct.unpack_from("<I", raw, 52)
        parent, = struct.unpack_from("<q", raw, 60 + 12 * child_count)
        name, enabled, _ = game_object(game_object_id)
        if not enabled:
            return None, False
        area = map_names.get(slug(name).replace("-", ""))
        inherited_area, active = context(parent) if parent else (None, True)
        return area or inherited_area, active

    areas = defaultdict(set)
    for home_type, table_type in (("Monsterhome", "EnemyGroupTableSpec"), ("NPCHome", "NPCGroupTableSpec")):
        for game_object_id, raw in records[home_type].values():
            stream = io.BytesIO(raw)
            read_exact(stream, 8)  # Home type and handle radius
            aligned_string(stream)
            read_exact(stream, 4)  # Movement multiplier
            capacities = unpack(stream, "<2I")
            read_exact(stream, 44)  # Overlap, spawn timing, look direction and path field
            tables = [local_pointer(stream), local_pointer(stream)]
            enabled = [table for capacity, table in zip(capacities, tables) if capacity and table]
            if not enabled:
                continue
            _, active, components = game_object(game_object_id)
            if not active:
                continue
            transform = next((path for path in components if object_data(path)[0] == 4), None)
            if transform is None:
                continue
            area, active = context(transform)
            if active and area:
                for table in enabled:
                    areas[records[table_type][table][0]].add(area)
    return areas


def enemy(asset, raw, tables, records, controllers, effect_names, commands):
    stream = io.BytesIO(raw)
    aligned_string(stream)  # Designer comment
    name = localized(stream, tables)
    localized(stream, tables)
    _, category, grade, _ = unpack(stream, "<4I")
    if not name or not category:
        return None
    archetype = local_pointer(stream)
    tags, = unpack(stream, "<I")
    read_exact(stream, 12 * tags)
    health, xp, kill_groups = unpack(stream, "<3I")
    read_exact(stream, 12 * kill_groups + 12)  # Kill groups and knockback / AI timing
    aggressive, = unpack(stream, "<I")
    passive = passive_effects(stream, effect_names)
    model = local_pointer(stream)
    read_exact(stream, 24)  # Mesh and effects offsets
    controller = local_pointer(stream)
    family = records["EnemyArchetype"][archetype][0] if archetype else ""
    if category == 2:
        # A localized Skin prompt belongs to the corpse interaction for these animals.
        skinning = any(tables["enemy"].get(k.decode()) == "Skin"
                       for k in re.findall(rb"enemy_[a-z0-9_]+_tooltip", raw))
        attacks = animal_attacks(controllers.get(controller, b""))
    elif category == 1 and family in {"Zombie_Crawler", "Zombie_Default", "Zombie_Decayed_OnDeath"}:
        skinning = False
        attacks = ("Crawler swing",) if family == "Zombie_Crawler" else ("Melee",)
        if family == "Zombie_Decayed_OnDeath":
            attacks += ("Decayed Remains on death",)
    else:
        skinning, attacks = False, tuple(commands.get(family, ()))
    return Prototype(asset, CATEGORIES[category], name, GRADES[grade], model=model,
                     archetype=family, health=health, xp=xp, passive=passive, abilities=attacks,
                     skinning=skinning, aggressive=bool(aggressive))


def npc(asset, raw, tables, records, effect_names):
    stream = io.BytesIO(raw)
    aligned_string(stream)
    name = aligned_string(stream).strip()
    portrait = local_pointer(stream)
    title = aligned_string(stream).strip()
    title = localized(stream, tables) or title
    read_exact(stream, 12)  # Home position
    aligned_string(stream)
    localized(stream, tables)
    local_pointer(stream)  # Archetype
    grade, tag_count = unpack(stream, "<II")
    read_exact(stream, 12 * tag_count + 8)  # Tags, custom tag flags and general flags
    faction = local_pointer(stream)
    custom_health, health, custom_xp, xp = unpack(stream, "<4I")
    read_exact(stream, 28)  # Kill group, death message, knockback and AI timing
    aggressive, = unpack(stream, "<I")
    passive = passive_effects(stream, effect_names)
    read_exact(stream, 48 + 120)  # Appearance randomizers, gender and ten appearance pointers
    weapons = []
    for _ in range(2):
        pointer = local_pointer(stream)
        if pointer:
            weapon, payload = records["Weapon"][pointer]
            item_key = re.search(rb"items_[a-z0-9_]+", payload[:400])
            weapons.append(tables["items"].get(item_key[0].decode(), weapon) if item_key else weapon)
    faction_name = records["Faction"][faction][0] if faction else ""
    return Prototype(asset, "NPCs", name, GRADES[grade], portrait=portrait,
                     faction=faction_name, title=title, health=health if custom_health else 0,
                     xp=xp if custom_xp else 0, weapons=tuple(weapons), passive=passive,
                     aggressive=bool(aggressive))


def slug(value):
    return re.sub(r"[^a-z0-9]+", "-", value.casefold()).strip("-")


def is_combat_npc(prototype, encounters):
    return any(enabled and (
        prototype.aggressive
        or re.search(r"guard|warden", table, re.I)
        or (prototype.asset.startswith("NPC_") and prototype.weapons)
    ) for _, enabled, table in encounters)


def summarize(prototypes, links, areas):
    sets = defaultdict(list)
    standard_names = {(row.category, row.faction, row.name.casefold())
                      for row in prototypes.values() if row.grade == "Standard"}
    for pointer, row in prototypes.items():
        if row.grade == "Elite" and (
            row.name.casefold().startswith("elite ")
            or (row.category, row.faction, row.name.casefold()) in standard_names
        ):
            continue
        if row.category == "NPCs":
            if row.faction in NON_ENEMY_FACTIONS or not row.name or not is_combat_npc(row, links[pointer]):
                continue
            key = slug(f"{row.faction}-{row.name}")
        else:
            element = row.archetype.removeprefix("Elite_")
            key = slug(row.name)
            if element in ELEMENTS and element.lower() not in key.split("-"):
                key = f"{key}-{element.lower()}"
        if f"{row.category.lower()}-{key}" in EXCLUDED_ENEMY_IDS:
            continue
        sets[row.category, key, row.grade].append((pointer, row))

    results = defaultdict(list)
    artwork = {}
    for (category, key, grade), variants in sets.items():
        rings = sorted({ring for pointer, _ in variants for ring, enabled, _ in links[pointer]
                        if ring is not None and enabled})
        disabled = any(not enabled for pointer, _ in variants for _, enabled, _ in links[pointer])
        enabled = any(enabled for pointer, _ in variants for _, enabled, _ in links[pointer])
        minimum = rings[0] if rings else None
        selected = [(path, row) for path, row in variants
                    if any(ring == minimum and active for ring, active, _ in links[path])]
        candidates = selected or variants
        _, lead = min(candidates, key=lambda pair: ("tutorial" in pair[1].asset.lower(), pair[1].asset))
        name = lead.name
        if lead.title and name == "Warden":
            name = f"{name} · {lead.title}"
        stats = {}
        if minimum:
            for field in ("health", "xp"):
                values = [getattr(row, field) for _, row in selected if getattr(row, field) > 0]
                if values:
                    stats[field] = [min(values), max(values)]
        family = lead.archetype.removeprefix("Mutant_") if category == "Mutants" else ""
        if family.startswith("Other_"):
            family = "Summoned"
        element = lead.archetype.removeprefix("Elite_")
        ident = f"{category.lower()}-{key}"
        if ident in artwork:
            raise ValueError(f"Duplicate enemy entry {ident}")
        artwork[ident] = (lead.portrait, lead.model)
        group = NAMED_ELITES if grade == "Elite" else category
        results[group].append({
            "id": ident, "name": name, "category": category, "grade": grade, "rings": rings,
            "availability": "ring" if rings else "unverified" if enabled or not disabled else "disabled",
            "faction": lead.faction, "archetype": family, "element": element if element in ELEMENTS else "",
            "variantCount": len(variants), "stats": stats,
            "weapons": sorted({weapon for _, row in variants for weapon in row.weapons}),
            "passives": sorted({skill for _, row in variants for skill in row.passive}),
            "attacks": sorted({attack for _, row in variants for attack in row.abilities}),
            "areas": sorted({area for path, _ in variants for _, enabled, table in links[path] if enabled
                             for area in areas.get(table, ())}),
            "skinning": any(row.skinning for _, row in variants),
            "questOnly": bool(selected) and all(
                "quest" in table.lower() for path, _ in variants
                for _, active, table in links[path] if active
            ),
            "tutorialMinimum": bool(minimum) and all(
                "tutorial" in table.lower() for path, _ in selected
                for ring, active, table in links[path] if active and ring == minimum
            ),
        })
    return [{
        "id": slug(group), "name": group,
        "entries": sorted(results[group], key=lambda row: (
            row["rings"][0] if row["rings"] else float("inf"), row["name"].casefold()
        )),
    } for group in GROUPS], artwork


def installed_enemies(package, version):
    data = package / "PersistOnlineClient_Data"
    tables = tables_for(data)
    with (data / "resources.assets").open("rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as assets:
        records = records_in(data, assets)
        areas = spawn_areas(data, assets, records)
        controllers = {path: assets[offset:offset + size]
                       for path, offset, size in serialized_objects(assets, 91)}
    effect_names = {}
    for path, (name, payload) in records["Effect"].items():
        keys = re.findall(rb"effect_[a-z0-9_]+", payload[:600])
        labels = [tables["effect"].get(key.decode()) for key in keys if b"description" not in key]
        fallback = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", name.removesuffix(".Effect"))
        effect_names[path] = next((label for label in labels if label), fallback)
    commands = attack_commands(records)
    prototypes = {}
    links = defaultdict(list)
    for kind, read in (("Enemy", enemy), ("NPC", npc)):
        links.update(encounter_links(records, kind))
        for path, (name, content) in records[kind].items():
            try:
                row = (read(name, content, tables, records, controllers, effect_names, commands)
                       if kind == "Enemy" else read(name, content, tables, records, effect_names))
            except (ValueError, KeyError, IndexError, struct.error) as error:
                raise ValueError(f"Could not read {kind} prototype {name}: {error}") from error
            if row:
                prototypes[path] = row
    groups, artwork = summarize(prototypes, links, areas)
    return {"clientVersion": version, "groups": groups}, artwork
