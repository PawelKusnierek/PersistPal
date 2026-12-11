"""Export the Windows client's skill chooser artwork, node sprites and badge icons."""

import io
import json
import math
import mmap
import re
import struct
import subprocess
import tempfile
from pathlib import Path

from persist_localization import aligned_string, serialized_objects, unpack
from persist_skills import english_skills, localized_reference, skill_resources
from persist_world_map import STREAM, STREAM_NAME


ATLAS_NAME = "RankingIconsCharacter"
NODE_SIZE = 160
ULTIMATE_SIZE = (480, 150)
OVERLAY_SIZE = 96
STATIC_SPRITES = {
    "cooldown": "Cooldown_Enhancer", "stamina": "Stamina_Enhancer", "impact": "Impact_Enhancer",
    "normal": "Regular_Badge", "ultimate": "Ultimate_Badge",
}
STATIC_SPRITES.update({f"gate-{level}": f"Badge{level}" for level in range(10, 50, 5)})
NO_ATLAS_OFFSET = re.compile(rb"\x00\x00\x80\xbf\x00\x00\x80\xbf")


def calls_ffmpeg(arguments, pixels):
    try:
        return subprocess.run(
            ["ffmpeg", "-hide_banner", "-loglevel", "error", *arguments],
            input=pixels, capture_output=True, check=True,
        ).stdout
    except FileNotFoundError as error:
        raise ValueError("FFmpeg is required for the skill icon export") from error
    except subprocess.CalledProcessError as error:
        detail = error.stderr.decode("utf-8", errors="replace").strip()
        raise ValueError(f"FFmpeg could not process a skill texture: {detail}") from error


def read_sprite(label, payload):
    atlas_tags, atlas_file, atlas, texture_file, texture, alpha_file, alpha, secondary = struct.unpack_from(
        "<iiqiqiqi", payload, 84
    )
    if any((atlas_tags, atlas_file, atlas, texture_file, alpha_file, alpha, secondary)) or not texture:
        raise ValueError(f"{label} uses an unsupported sprite packing")
    x, y, width, height = struct.unpack_from("<4f", payload)
    if not all(math.isfinite(value) for value in (x, y, width, height)) or min(width, height) < 1:
        raise ValueError(f"{label} has an invalid sprite rectangle")
    # The render rectangle trims transparent padding and neighboring atlas cells.
    # Keep the original bounds for placement, then clip sampled pixels to the trim.
    trim = None
    for match in NO_ATLAS_OFFSET.finditer(payload):
        marker = match.start()
        if marker % 4 or marker < 108 or marker + 28 > len(payload):
            continue
        tx, ty, tw, th, dx, dy = struct.unpack_from("<6f", payload, marker - 24)
        settings, = struct.unpack_from("<I", payload, marker + 8)
        if (settings == 64 and 0 < tw <= width + 1 and 0 < th <= height + 1
                and abs(tx - x - dx) < 0.01 and abs(ty - y - dy) < 0.01):
            trim = (round(tx), round(ty), round(tx + tw), round(ty + th))
            break
    return texture, (round(x), round(y), round(x + width), round(y + height)), trim


def read_texture(payload, stream):
    _, width, height, image_size, _, fmt, mip_count = struct.unpack_from("<7I", payload)
    path = payload.rfind(STREAM_NAME)
    if path < STREAM.size or not width or not height or not mip_count:
        raise ValueError("Expected a streamed skill texture")
    offset, size, path_size = STREAM.unpack_from(payload, path - STREAM.size)
    if size != image_size or path_size != len(STREAM_NAME):
        raise ValueError("Skill texture stream size differs from its record")

    pixel_count = width * height
    stream.seek(offset)
    pixels = stream.read(size)
    if len(pixels) != size:
        raise ValueError("Skill texture is truncated")
    if fmt in (3, 4):
        channels = {3: 3, 4: 4}[fmt]
        top_level = pixels[:pixel_count * channels]
        if len(top_level) != pixel_count * channels:
            raise ValueError("Skill texture has an invalid RGB size")
        if channels == 4:
            return width, height, top_level
        rgba = bytearray(b"\xff" * (4 * pixel_count))
        for channel in range(3):
            rgba[channel::4] = top_level[channel::3]
        return width, height, rgba

    if fmt not in (10, 12):
        raise ValueError(f"Unsupported skill texture format {fmt}")
    block_size = {10: 8, 12: 16}[fmt]
    top_level_size = ((width + 3) // 4) * ((height + 3) // 4) * block_size
    if len(pixels) < top_level_size:
        raise ValueError("Skill texture has an invalid DXT size")
    codec = {10: b"DXT1", 12: b"DXT5"}[fmt]
    dds = struct.pack("<4s7I44xII4s20xI16x", b"DDS ", 124, 0x81007,
                      height, width, top_level_size, 0, 1, 32, 4, codec, 0x1000)
    with tempfile.TemporaryDirectory(prefix="persist-skill-texture-") as workdir:
        image = Path(workdir) / "sprite.dds"
        image.write_bytes(dds + pixels[:top_level_size])
        decoded = calls_ffmpeg(
            ["-threads", "1", "-i", str(image), "-frames:v", "1", "-threads", "1",
             "-f", "rawvideo", "-pix_fmt", "rgba", "pipe:1"],
            b"",
        )
    if len(decoded) != 4 * pixel_count:
        raise ValueError("FFmpeg returned the wrong skill texture dimensions")
    return width, height, decoded


def blit(target, stride, x, y, width, height, source, rect, trim, contain=False):
    """Scale a Unity sprite rectangle into a top-origin web atlas cell."""
    source_width, source_height, rgba = source
    left, bottom, right, top = rect
    crop_width, crop_height = right - left, top - bottom
    if not (0 <= left < right <= source_width and 0 <= bottom < top <= source_height):
        raise ValueError("Skill sprite rectangle extends beyond its texture")
    if contain:
        scale = min(width / crop_width, height / crop_height)
        fitted_width, fitted_height = round(crop_width * scale), round(crop_height * scale)
        x += (width - fitted_width) // 2
        y += (height - fitted_height) // 2
        width, height = fitted_width, fitted_height
    columns = [(left + min(crop_width - 1, int((i + 0.5) * crop_width / width))) * 4 for i in range(width)]
    clip_left, clip_bottom, clip_right, clip_top = trim or rect
    columns = [offset if clip_left <= offset // 4 < clip_right else None for offset in columns]
    for row in range(height):
        source_row = top - 1 - int((row + 0.5) * crop_height / height)
        if not clip_bottom <= source_row < clip_top:
            continue
        source_start = source_row * source_width * 4
        target_start = (x + (y + row) * stride) * 4
        target[target_start:target_start + 4 * width] = b"".join(
            rgba[source_start + offset:source_start + offset + 4] if offset is not None else b"\0" * 4
            for offset in columns
        )


def webp(width, height, pixels, lossless=False):
    return calls_ffmpeg(
        ["-f", "rawvideo", "-pixel_format", "rgba", "-video_size", f"{width}x{height}", "-i", "pipe:0",
         "-frames:v", "1", "-c:v", "libwebp", "-lossless", str(int(lossless)), "-quality", "86",
         "-compression_level", "4", "-f", "webp", "pipe:1"],
        pixels,
    )


def sprite_links(data):
    resources = skill_resources(data)
    keys, _ = english_skills(data)
    tree_labels, nodes = {}, {}
    for label, payload in resources["SkillSystemSpec"].values():
        reader = io.BytesIO(payload)
        unpack(reader, "<iq")  # Category
        key = localized_reference(reader, keys)
        tree_labels[key.removeprefix("skill_system_")] = label
    for label, payload in resources["SkillSpec"].values():
        reader = io.BytesIO(payload)
        aligned_string(reader)
        localized_reference(reader, keys)
        unpack(reader, "<II")
        icon, overlay = unpack(reader, "<iq"), unpack(reader, "<iq")
        nodes[label.removesuffix(".Skill")] = icon, overlay
    return tree_labels, nodes


def atlas_inputs(data, catalog, assets):
    tree_labels, nodes = sprite_links(data)
    trees = {tree["id"]: tree for category in catalog["categories"] for tree in category["trees"]}
    wanted = {tree_labels[key] for key in trees} | set(STATIC_SPRITES.values())
    pointers = {}
    for key, tree in trees.items():
        bases = [*tree["passives"], *tree["actives"], tree["ultimate"]]
        for node in bases:
            icon, _ = nodes[node["id"]]
            if icon[0] or not icon[1]:
                raise ValueError(f"No local client sprite for {node['id']}")
            pointers[node["id"]] = icon[1]
            for spec in node.get("specializations", []):
                _, overlay = nodes[spec["id"]]
                if overlay[0] or not overlay[1]:
                    raise ValueError(f"No local specialization overlay for {spec['id']}")
                pointers[spec["id"]] = overlay[1]

    texture_objects = {path: (offset, size) for path, offset, size in serialized_objects(assets, 28)}
    sprites = {}
    named_sprites = {}
    pointer_ids = set(pointers.values())
    for path, offset, size in serialized_objects(assets, 213):
        reader = io.BytesIO(assets[offset:offset + size])
        label = aligned_string(reader)
        if path not in pointer_ids and label not in wanted:
            continue
        texture, rect, trim = read_sprite(label, reader.read())
        sprites[path] = texture, rect, trim
        if label in wanted:
            pos, size = texture_objects[texture]
            texture_label = aligned_string(io.BytesIO(assets[pos:pos + min(size, 256)]))
            if label in STATIC_SPRITES.values() or texture_label == ATLAS_NAME:
                if label in named_sprites:
                    raise ValueError(f"Duplicate client sprite named {label}")
                named_sprites[label] = path
    chooser = {key: named_sprites[tree_labels[key]] for key in trees}
    overlays = {key: named_sprites[label] for key, label in STATIC_SPRITES.items()}
    return trees, chooser, overlays, pointers, sprites, texture_objects


def export_skill_icons(package, catalog, repo):
    data = package / "PersistOnlineClient_Data"
    destination = repo / "images/skill-planner"
    destination.mkdir(exist_ok=True)
    manifest = {"clientVersion": catalog["clientVersion"], "trees": {}, "overlays": {}}
    with ((data / "resources.assets").open("rb") as file,
          mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as assets,
          (data / STREAM_NAME.decode("ascii")).open("rb") as stream,
          tempfile.TemporaryDirectory(dir=destination.parent, prefix=".skill-icons-") as stage_dir):
        stage = Path(stage_dir)
        trees, chooser, overlays, pointers, sprites, textures = atlas_inputs(data, catalog, assets)

        def place(sprite, canvas, stride, x, y, width, height, contain=False, cache=None):
            texture, rect, trim = sprites[sprite]
            source = cache.get(texture) if cache is not None else None
            if source is None:
                offset, size = textures[texture]
                reader = io.BytesIO(assets[offset:offset + size])
                aligned_string(reader)
                source = read_texture(reader.read(), stream)
                if cache is not None:
                    cache[texture] = source
            blit(canvas, stride, x, y, width, height, source, rect, trim, contain)

        def pack_icons(mapping, filename, columns, cell_size):
            width = columns * cell_size
            height = math.ceil(len(mapping) / columns) * cell_size
            canvas = bytearray(width * height * 4)
            cache = {}
            entries = {}
            for index, (key, sprite) in enumerate(mapping.items()):
                x, y = index % columns * cell_size, index // columns * cell_size
                place(sprite, canvas, width, x, y, cell_size, cell_size, contain=True, cache=cache)
                entries[key] = [x, y, cell_size, cell_size]
            (stage / filename).write_bytes(webp(width, height, canvas, lossless=True))
            return {"size": [width, height], "sprites": entries}

        manifest["chooser"] = pack_icons(chooser, "chooser.webp", 5, OVERLAY_SIZE)
        specialization_ids = {spec["id"] for tree in trees.values() for base in tree["actives"]
                              for spec in base["specializations"]}
        overlays.update({key: pointers[key] for key in sorted(specialization_ids)})
        manifest["overlays"] = pack_icons(overlays, "overlays.webp", 12, OVERLAY_SIZE)

        for key, tree in trees.items():
            nodes = [*tree["passives"], *tree["actives"]]
            columns = 4
            width = columns * NODE_SIZE
            banner_y = math.ceil(len(nodes) / columns) * NODE_SIZE
            banner_width, banner_height = ULTIMATE_SIZE
            height = banner_y + banner_height
            canvas = bytearray(width * height * 4)
            entries = {}
            for index, node in enumerate(nodes):
                x, y = index % columns * NODE_SIZE, index // columns * NODE_SIZE
                place(pointers[node["id"]], canvas, width, x, y, NODE_SIZE, NODE_SIZE)
                entries[node["id"]] = [x, y, NODE_SIZE, NODE_SIZE]
            ultimate_id = tree["ultimate"]["id"]
            place(pointers[ultimate_id], canvas, width, 0, banner_y, banner_width, banner_height)
            entries[ultimate_id] = [0, banner_y, banner_width, banner_height]
            (stage / f"{key}.webp").write_bytes(webp(width, height, canvas))
            manifest["trees"][key] = {"size": [width, height], "sprites": entries}

        for atlas in stage.iterdir():
            output = destination / atlas.name
            if not output.exists() or atlas.read_bytes() != output.read_bytes():
                atlas.replace(output)
    path = repo / "_data/skill_planner_art.json"
    contents = json.dumps(manifest, indent=2, ensure_ascii=False) + "\n"
    if not path.exists() or path.read_text(encoding="utf-8") != contents:
        path.write_text(contents, encoding="utf-8", newline="\n")
    print(f"Exported the chooser, {len(trees)} tree atlases, and the shared badge and upgrade overlays.")
