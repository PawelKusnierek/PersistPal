"""Export the Windows client's effect records, tooltips and HUD sprites."""

import hashlib
import io
import mmap
import re
import struct
from collections import Counter
from contextlib import ExitStack
from functools import lru_cache

from persist_localization import aligned_string, read_exact, read_table, serialized_objects, unpack
from persist_skill_icons import blit, read_sprite, read_texture, webp
from persist_skill_tooltips import (
    RICH_TEXT, TooltipData, TooltipGraph, pointers, read_resources, ref,
)
from persist_skills import local_pointer
from persist_world_map import STREAM, STREAM_NAME


VERIFIED_VERSION = "0.7.0.12"
ICON_SIZE = 64
ICON_COLUMNS = 20
ATLAS_NAME = "icons.webp"
# The keys are the client's EffectType values.
GROUPS = {
    1: ("physical-debuffs", "Physical debuffs"),
    2: ("mental-debuffs", "Mental debuffs"),
    12: ("elemental-debuffs", "Elemental debuffs"),
    0: ("buffs", "Buffs"),
    10: ("food-buffs", "Food buffs"),
}


def slug(value):
    return re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")


def clean_text(value):
    value = re.sub(r"<br\s*/?>", "\n", value, flags=re.I)
    return "\n".join(line.strip() for line in RICH_TEXT.sub("", value).splitlines()).strip()


def localization_reference(reader, data):
    fallback = aligned_string(reader)
    key = table_key(reader, data.ids) or fallback
    literal = "" if re.fullmatch(r"[a-z0-9]+(?:_[a-z0-9]+)+", fallback) else fallback
    return key, data.english.get(key, literal)


def table_key(reader, ids):
    aligned_string(reader)  # Table name or GUID
    entry, = unpack(reader, "<q")
    key = aligned_string(reader)
    read_exact(reader, 12)  # Localization arguments and managed reference header
    return ids.get(entry) or key


class EffectTooltip(TooltipGraph):
    def localized(self, reader, fallback):
        key = table_key(reader, self.data.ids)
        enabled, = unpack(reader, "<I")
        return self.data.english.get(key, fallback) if enabled else fallback

    def render(self):
        lines = []
        for root in self.roots:
            parts = self.recover_text(root)
            line = clean_text("".join(self.format_part(part) for part in parts))
            if line:
                lines.append(line)
        return "\n".join(lines)

    def format_part(self, part):
        if isinstance(part, str):
            return part
        if "keyword" in part:
            return part["keyword"]
        if "values" in part:
            values = part["values"]
            skill = self.data.nodes.get(part["skill"])
            if skill and not skill.get("parent") and part["first"] == 0 and len(values) > 1:
                values = values[1:]  # Rank zero is the unlearned state for the skill itself.
            if len(set(values)) == 1:
                return values[0]
            return f"{values[0]} to {values[-1]}"
        # A skill specialization or equipment table needs its own context.
        self.unresolved.add("Conditional tooltip section")
        return ""


def read_effect(asset, payload, data):
    reader = io.BytesIO(payload)
    key, name = localization_reference(reader, data)
    graph, = unpack(reader, "<I")
    _, description = localization_reference(reader, data)
    read_exact(reader, 12)
    roots = pointers(payload, reader.tell())
    read_exact(reader, 4 + 8 * len(roots))
    read_exact(reader, 104)  # Description and visibility graph fields and group pointer
    kind, = unpack(reader, "<I")
    if kind not in GROUPS or not name or asset.startswith(("DummyDebuff", "GodEffect.", "GodSpeed")):
        return None
    if kind == 0 and (key.endswith("_immunity") or name.casefold().endswith(" immunity")):
        return None
    icon = local_pointer(reader)
    if graph not in (0, 1):
        raise ValueError(f"Unknown tooltip layout for {asset}")
    vfx, = unpack(reader, "<I")
    read_exact(reader, vfx * 96)
    duration_mode, = unpack(reader, "<I")
    read_exact(reader, 12)  # Immunity pointer
    duration, = unpack(reader, "<i")
    duration_input = read_exact(reader, 76)
    can_tick, tick, _, can_stack, max_stacks, _, custom_stacks = unpack(reader, "<7i")
    if duration_mode not in (0, 1, 2):
        raise ValueError(f"Unknown duration mode for {asset}")
    skill = data.nodes.get(asset.split(".Effect")[0]) or data.nodes.get(asset.split(".")[0])
    partial = False
    if re.search(r"\{\d+\}", description):
        description = ""
    if graph and roots and not description:
        tooltip = EffectTooltip(skill or {"id": "", "maxRank": 0}, payload, data, roots=roots)
        description = tooltip.render()
        partial = bool(tooltip.unresolved)
    if duration_mode == 2:
        # A functional duration can still read a constant ScriptGraphIntObject.
        input_mode, _, file_id, path, use_object = struct.unpack_from("<iiiqi", duration_input, 32)
        if (input_mode == 1 and file_id == 0 and use_object == 1
                and data.values.get(path, ("",))[0] == "ScriptGraphIntObject"):
            duration = data.numeric(path, table=False)
        else:
            duration = None
    return {
        "id": slug(key.removeprefix("effect_") or asset),
        "asset": asset,
        "name": name,
        "type": GROUPS[kind][0],
        "description": clean_text(description),
        "descriptionPartial": partial,
        "skill": skill["name"] if skill else "",
        "skillId": skill["id"] if skill else "",
        "skillTree": data.skill_trees.get(skill["id"], "") if skill else "",
        "sprite": icon,
        "duration": duration if duration_mode and duration and duration > 0 else None,
        "tick": tick if can_tick == 1 and tick > 0 else None,
        "maxStacks": max_stacks if can_stack == 1 and custom_stacks == 0 and max_stacks > 1 else None,
    }


def food_group_fields(payload):
    reader = io.BytesIO(payload)
    aligned_string(reader)  # Name fallback
    table_key(reader, {})
    icon = local_pointer(reader)
    read_exact(reader, 16)  # Group type and parent pointer
    description_root = ref(payload, reader.tell() + 56)
    read_exact(reader, 216)  # Group description and tier display graphs
    count, = unpack(reader, "<I")
    if not 0 < count <= (len(payload) - reader.tell()) // 24:
        raise ValueError("Unexpected cooking group tier count")
    tiers = [(local_pointer(reader), local_pointer(reader)) for _ in range(count)]
    return icon, description_root, tiers


def apply_food_group(payload, records, data):
    icon, description_root, tiers = food_group_fields(payload)
    for target, value in tiers:
        effect = records[target]
        if effect["type"] != "food-buffs":
            raise ValueError("Cooking group points to a different effect type")
        tooltip = EffectTooltip(None, payload, data, roots=(description_root,),
                                inputs={"Value": data.numeric(value, table=False)})
        description = tooltip.render()
        if description and not tooltip.unresolved:
            effect["description"] = description
        effect["sprite"] = effect["sprite"] or icon


def client_effects(data_path, skill_catalog, skill_tooltips):
    data = TooltipData(data_path, skill_catalog)
    data.skill_trees = {}
    for category in skill_catalog["categories"]:
        for tree in category["trees"]:
            for skill in [*tree["passives"], *tree["actives"], tree["ultimate"]]:
                data.skill_trees[skill["id"]] = tree["id"]
                for specialization in skill.get("specializations", []):
                    data.skill_trees[specialization["id"]] = tree["id"]
    bundles = data_path / "StreamingAssets/aa/StandaloneWindows64"
    keys = read_table(bundles / "localization-assets-shared_assets_all.bundle", "effect")
    english = read_table(bundles / "localization-string-tables-english(en)_assets_all.bundle", "effect", "en")
    data.ids.update(keys)
    data.english.update({key: english[entry] for entry, key in keys.items() if entry in english})

    records, groups = {}, []
    wanted = {"Effect", "EffectGroup"}
    for path, kind, asset, payload in read_resources(data_path, wanted):
        if kind == "EffectGroup":
            groups.append(payload)
        elif record := read_effect(asset, payload, data):
            records[path] = record

    for payload in groups:
        apply_food_group(payload, records, data)

    formatter = EffectTooltip(None, b"", data, roots=())
    for row in records.values():
        if row["description"] or row.get("skillId") not in skill_tooltips:
            continue
        lines = skill_tooltips[row["skillId"]]["lines"]
        row["skillDescription"] = "\n".join(
            clean_text("".join(formatter.format_part(part) for part in line))
            for line in lines if line and not (isinstance(line[0], dict) and
                                               any(field in line[0] for field in ("armor", "options", "include")))
        ).strip()

    if not records:
        raise ValueError("No client effect records were found")
    return records


def assign_ids(records):
    names = Counter(record["name"] for record in records.values())
    # Keep the base record’s public URL when it shares a localization key with a variant.
    ordered = sorted(records.values(), key=lambda row: (
        slug(row["asset"].removesuffix(".Effect")) != row["id"], row["asset"].lower(),
    ))
    used = set()
    for entry in ordered:
        base = entry["id"]
        if base in used:
            entry["id"] = slug(entry["asset"])
            if entry["id"] in used:
                entry["id"] = f'{base}-{entry["id"]}'
        if entry["id"] in used:
            raise ValueError(f'Duplicate effect identifier for {entry["asset"]}')
        used.add(entry["id"])
        if names[entry["name"]] > 1:
            entry["variant"] = entry["asset"]


def icon_inputs(assets, requested):
    sprites = {}
    for path, offset, size in serialized_objects(assets, 213):
        if path in requested:
            reader = io.BytesIO(assets[offset:offset + size])
            name = aligned_string(reader)
            sprites[path] = read_sprite(name, reader.read())
    if sprites.keys() != requested:
        raise ValueError("One or more icons no longer resolve to a sprite")
    pointers_needed = {sprite[0] for sprite in sprites.values()}
    textures = {}
    for path, offset, size in serialized_objects(assets, 28):
        if path in pointers_needed:
            reader = io.BytesIO(assets[offset:offset + size])
            aligned_string(reader)
            textures[path] = reader.read()
    return sprites, textures


def atlas(data_path, effects, render):
    requested = {row["sprite"] for row in effects if row["sprite"]}
    with ExitStack() as stack:
        file = stack.enter_context((data_path / "resources.assets").open("rb"))
        assets = stack.enter_context(mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ))
        sprites, textures = icon_inputs(assets, requested)
        stream = stack.enter_context((data_path / STREAM_NAME.decode()).open("rb"))
        texture_hashes = {}
        for texture, payload in textures.items():
            path = payload.rfind(STREAM_NAME)
            if path < STREAM.size:
                raise ValueError("Expected a streamed effect icon texture")
            offset, length, _ = STREAM.unpack_from(payload, path - STREAM.size)
            stream.seek(offset)
            texture_hashes[texture] = hashlib.sha256(read_exact(stream, length)).hexdigest()

        icons = {}
        for row in effects:
            sprite = row.pop("sprite")
            if sprite:
                row["icon"] = icons.setdefault(sprites[sprite], len(icons))
        height = ((len(icons) + ICON_COLUMNS - 1) // ICON_COLUMNS) * ICON_SIZE
        width = ICON_COLUMNS * ICON_SIZE
        digest = hashlib.sha256()
        pixels = bytearray(width * height * 4) if render else None
        decoded = lru_cache(maxsize=3)(lambda texture: read_texture(textures[texture], stream))
        for (texture, rect, trim), index in icons.items():
            digest.update(repr((texture_hashes[texture], rect, trim)).encode("ascii"))
            if render:
                blit(pixels, width, index % ICON_COLUMNS * ICON_SIZE, index // ICON_COLUMNS * ICON_SIZE,
                     ICON_SIZE, ICON_SIZE, decoded(texture), rect, trim, contain=True)
        art = {"size": ICON_SIZE, "columns": ICON_COLUMNS, "count": len(icons),
               "sourceHash": digest.hexdigest()}
        images = {}
        if render:
            images[ATLAS_NAME] = webp(width, height, pixels, lossless=True)
            disgusted = next(row["icon"] for row in effects if row["id"] == "disgusted")
            texture, rect, trim = next(sprite for sprite, index in icons.items() if index == disgusted)
            badge_size = 24
            badge = bytearray(badge_size * badge_size * 4)
            blit(badge, badge_size, 0, 0, badge_size, badge_size, decoded(texture), rect, trim, contain=True)
            images["navigation.webp"] = webp(badge_size, badge_size, badge, lossless=True)
        return art, images


def installed_effects(package, version, skill_catalog, skill_tooltips, render=False):
    if version != VERIFIED_VERSION:
        raise ValueError(f"Effect record layout was verified for client {VERIFIED_VERSION}; review client {version}")
    data_path = package / "PersistOnlineClient_Data"
    records = client_effects(data_path, skill_catalog, skill_tooltips)
    assign_ids(records)
    effects = sorted(records.values(), key=lambda row: (row["name"].casefold(), row["id"]))
    art, images = atlas(data_path, effects, render)
    for row in effects:
        for field in ("descriptionPartial", "skill", "skillId", "skillTree", "skillDescription",
                      "duration", "tick", "maxStacks"):
            if not row.get(field):
                row.pop(field, None)
    return {"clientVersion": version, "types": dict(GROUPS.values()), "art": art, "effects": effects}, images
