"""Read cooking recipes and their food-buff links from the Windows client."""

import hashlib
import io
import mmap
from collections import defaultdict

from persist_effects import food_group_fields, icon_inputs, slug
from persist_localization import aligned_string, read_exact, unpack
from persist_skill_icons import blit, read_texture, webp
from persist_skill_tooltips import read_resources
from persist_skills import local_pointer, pointer_array
from persist_weapons import NOT_IN_GAME, QUALITIES, localization, localized_item_string
from persist_world_map import STREAM, STREAM_NAME


VERIFIED_VERSION = "0.7.0.12"
ITEM_MODIFIER_SIZE = 132
ICON_ATLAS = "cooking-recipes.webp"
ICON_SIZE = 64
ICON_COLUMNS = 16


def item_header(payload, english, by_key):
    reader = io.BytesIO(payload)
    item_type, = unpack(reader, "<i")
    name = localized_item_string(reader, english, by_key)
    localized_item_string(reader, english, by_key)  # Description
    flags, = unpack(reader, "<I")
    if not name:
        raise ValueError("A cooking item has no English name")
    return reader, item_type, name, flags


def consume_modifier_header(reader):
    keyword_count, = unpack(reader, "<I")
    read_exact(reader, 12 * keyword_count + 4)  # Item keywords and equipment slot
    sprite = local_pointer(reader)
    read_exact(reader, 336)  # Fields before the consumeRequirements array
    requirement_count, count = unpack(reader, "<2I")
    if requirement_count:
        raise ValueError("Unexpected consume requirements on a cooking item")
    return sprite, count


def require_item_tag(reader, tags, expected_tag):
    tag_ids = pointer_array(reader)
    if not any(tags.get(tag) == expected_tag for tag in tag_ids):
        raise ValueError(f"Cooking item lacks the {expected_tag} tag")


def read_quality(reader):
    quality, = unpack(reader, "<I")
    if quality >= len(QUALITIES):
        raise ValueError("Unexpected cooking item quality")
    return QUALITIES[quality]


def consumable_quality(reader, tags, expected_tag):
    read_exact(reader, 20)  # Fields between consume modifiers and consumable tags
    require_item_tag(reader, tags, expected_tag)
    read_exact(reader, 8)  # Consume animation and sound volume
    sound_count, = unpack(reader, "<I")
    read_exact(reader, 12 * sound_count)  # Audio pointers may refer to other assets
    return read_quality(reader)


def ingredient_quality(reader, item_type, tags):
    if item_type == 11:  # Consumable
        _, count = consume_modifier_header(reader)
        read_exact(reader, ITEM_MODIFIER_SIZE * count)
        return consumable_quality(reader, tags, "BaseIngredientTag")
    if item_type == 10:  # Commodity
        keyword_count, = unpack(reader, "<I")
        read_exact(reader, 260 + 12 * keyword_count)  # Remaining shared item fields
        aligned_string(reader)  # Comment
        read_exact(reader, 4)  # Maximum stack size
        require_item_tag(reader, tags, "BaseIngredientTag")
        return read_quality(reader)
    raise ValueError("Unexpected cooking ingredient item type")


def food_modifiers(reader, effects, tags):
    sprite, count = consume_modifier_header(reader)
    if not 0 < count <= len(effects):
        raise ValueError("Unexpected cooking consume modifier count")
    buffs = []
    for _ in range(count):
        start = reader.tell()
        modifier_type, hitpoints_command, hitpoints_value = unpack(reader, "<3i")
        effect = local_pointer(reader)
        command, = unpack(reader, "<i")
        if (modifier_type, hitpoints_command, hitpoints_value, command) != (2, 0, 0, 0) or effect not in effects:
            raise ValueError("Expected a food buff granted by an Effects/Gain modifier")
        buffs.append(effects[effect]["id"])
        reader.seek(start + ITEM_MODIFIER_SIZE)
    return buffs, consumable_quality(reader, tags, "CraftedFoodTag"), sprite


def read_recipe(payload):
    reader = io.BytesIO(payload)
    count, = unpack(reader, "<I")
    if not 0 < count <= (len(payload) - 20) // 16:
        raise ValueError("Invalid cooking ingredient count")
    ingredients = []
    for _ in range(count):
        item = local_pointer(reader)
        quantity, = unpack(reader, "<i")
        if not item or quantity <= 0:
            raise ValueError("Invalid cooking ingredient")
        ingredients.append((item, quantity))
    outcome = local_pointer(reader)
    pointer_array(reader)  # Recipe tags
    if not outcome or reader.read(1):
        raise ValueError("Unexpected cooking recipe outcome or trailing data")
    return outcome, ingredients


def cooking_icons(data, recipes, sprite_paths, render):
    width = ICON_COLUMNS * ICON_SIZE
    height = ((len(recipes) + ICON_COLUMNS - 1) // ICON_COLUMNS) * ICON_SIZE
    pixels = bytearray(width * height * 4) if render else None
    digest = hashlib.sha256()
    with ((data / "resources.assets").open("rb") as file,
          mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as assets,
          (data / STREAM_NAME.decode()).open("rb") as stream):
        sprites, textures = icon_inputs(assets, set(sprite_paths.values()))
        for index, recipe_id in enumerate(sorted(recipes)):
            texture, rect, trim = sprites[sprite_paths[recipe_id]]
            payload = textures[texture]
            position = payload.rfind(STREAM_NAME)
            if position < STREAM.size:
                raise ValueError(f"Expected a streamed inventory icon for {recipe_id}")
            offset, length, _ = STREAM.unpack_from(payload, position - STREAM.size)
            stream.seek(offset)
            digest.update(repr((recipe_id, rect, trim)).encode("ascii"))
            digest.update(payload[4:28])  # Texture dimensions, format and mip count
            digest.update(read_exact(stream, length))
            recipes[recipe_id]["icon"] = index
            if render:
                blit(pixels, width, index % ICON_COLUMNS * ICON_SIZE, index // ICON_COLUMNS * ICON_SIZE,
                     ICON_SIZE, ICON_SIZE, read_texture(payload, stream), trim or rect, trim, contain=True)

    art = {"columns": ICON_COLUMNS, "count": len(recipes), "sourceHash": digest.hexdigest()}
    return art, webp(width, height, pixels) if render else None


def installed_cooking(package, version, effect_catalog, render=False):
    if version != VERIFIED_VERSION:
        raise ValueError(f"Cooking layouts were verified on {VERIFIED_VERSION}. Review the installed client before exporting.")
    data = package / "PersistOnlineClient_Data"
    english, by_key = localization(data)
    wanted = {"CookingRecipe", "Consumable", "Commodity", "ConsumableTag", "Effect", "EffectGroup"}
    records = defaultdict(dict)
    for path, kind, asset, payload in read_resources(data, wanted):
        records[kind][path] = (asset, payload)

    reviewed = {row["asset"]: row for row in effect_catalog["effects"] if row["type"] == "food-buffs"}
    effects = {path: reviewed[asset] for path, (asset, _) in records["Effect"].items() if asset in reviewed}
    buffs = []
    grouped = set()
    for asset, payload in records["EffectGroup"].values():
        _, _, tiers = food_group_fields(payload)
        entries = [effects[path] for path, _ in tiers]
        first = entries[0]
        buffs.append({
            "id": slug(asset.removesuffix(".EffectGroup")),
            "name": first["name"].removesuffix(" (T1)"),
            "tiers": [entry["id"] for entry in entries],
        })
        grouped.update(entry["asset"] for entry in entries)
    if not grouped or grouped != reviewed.keys():
        raise ValueError("Cooking effect groups differ from the published effects. Review the effects export.")

    items = records["Consumable"] | records["Commodity"]
    tags = {path: asset for path, (asset, _) in records["ConsumableTag"].items()}
    recipes = {}
    recipe_inputs = {}
    sprite_paths = {}
    for asset, payload in records["CookingRecipe"].values():
        outcome, ingredients = read_recipe(payload)
        reader, item_type, name, flags = item_header(records["Consumable"][outcome][1], english, by_key)
        if flags & NOT_IN_GAME:
            continue
        if item_type != 11 or outcome in recipes:
            raise ValueError(f"Unexpected or duplicate cooking outcome for {asset}")
        granted, quality, sprite = food_modifiers(reader, effects, tags)
        recipe_id = "recipe-" + slug(asset.removeprefix("CookingRecipe."))
        if not sprite or recipe_id in sprite_paths:
            raise ValueError(f"Missing inventory icon or duplicate identifier for {asset}")
        recipes[outcome] = {
            "id": recipe_id,
            "name": name,
            "quality": quality,
            "buffs": granted,
        }
        sprite_paths[recipe_id] = sprite
        recipe_inputs[outcome] = ingredients
    if not recipes:
        raise ValueError("No cooking recipes were found")

    ingredient_items = {}
    for outcome, ingredients in recipe_inputs.items():
        rows = []
        for item, quantity in ingredients:
            if item in recipes:
                cooked = recipes[item]
                details = {"name": cooked["name"], "quality": cooked["quality"], "recipe": cooked["id"]}
            else:
                if item not in ingredient_items:
                    reader, item_type, name, _ = item_header(items[item][1], english, by_key)
                    ingredient_items[item] = {"name": name, "quality": ingredient_quality(reader, item_type, tags)}
                details = ingredient_items[item]
            rows.append({**details, "quantity": quantity})
        recipes[outcome]["ingredients"] = rows

    indexed_recipes = {recipe["id"]: recipe for recipe in recipes.values()}
    art, image = cooking_icons(data, indexed_recipes, sprite_paths, render)
    return {
        "clientVersion": version,
        "art": art,
        "buffs": sorted(buffs, key=lambda group: group["name"].casefold()),
        "recipes": sorted(recipes.values(),
                          key=lambda recipe: (QUALITIES.index(recipe["quality"]), recipe["name"].casefold())),
    }, image
