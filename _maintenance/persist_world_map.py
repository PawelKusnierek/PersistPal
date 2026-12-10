"""Compare and export the installed client's map artwork for the web viewer."""

import hashlib
import io
import json
import math
import mmap
import re
import shutil
import struct
import tempfile
from pathlib import Path
from typing import NamedTuple

from persist_localization import serialized_object_table


OUTPUT = Path(__file__).resolve().parents[1] / "images/world-map"
STREAM_NAME = b"resources.assets.resS"
OBJECT = struct.Struct("<qQII")
STREAM = struct.Struct("<QII")
TEXTURE_NAME = re.compile(r"WorldMap_(?:L0_)?\d+_\d+|WorldMapPaint_L0|Zones_\d+|"
                          r"Emblem_\d+|Ship_\d+|Skull_\d+|SafeZone", re.IGNORECASE)


class Texture(NamedTuple):
    width: int
    height: int
    format: int
    offset: int
    length: int


def read_font(content):
    for match in re.finditer(rb"\x00\x01\x00\x00", content):
        start = match.start()
        if start < 4:
            continue
        size, = struct.unpack_from("<I", content, start - 4)
        tables, = struct.unpack_from(">H", content, start + 4)
        if 8000 <= size <= len(content) - start and 6 <= tables <= 60:
            directory = content[start + 12:start + 12 + tables * 16]
            if len(directory) == tables * 16 and {b"cmap", b"head", b"name"}.issubset(
                entry[0] for entry in struct.iter_unpack(">4sIII", directory)
            ):
                return content[start:start + size]
    raise ValueError("Could not locate the world map font data")


def read_assets(data_dir):
    textures = {}
    layout_bytes = font = None
    with (data_dir / "resources.assets").open("rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as asset:
        _, classes, base, first, count = serialized_object_table(asset)
        for index in range(count):
            _, offset, size, type_index = OBJECT.unpack_from(asset, first + index * OBJECT.size)
            kind = classes[type_index]
            if kind not in (28, 49, 128):  # Texture2D, TextAsset, Font
                continue
            start = base + offset
            name_size, = struct.unpack_from("<I", asset, start)
            if not 0 < name_size <= min(80, size - 4):
                continue
            name = asset[start + 4:start + 4 + name_size].decode("utf-8", errors="replace")
            header = start + 4 + (name_size + 3) // 4 * 4
            if kind == 49 and name == "WorldMapLayout":
                length, = struct.unpack_from("<I", asset, header)
                if header + 4 + length > start + size:
                    raise ValueError("The world map layout extends beyond its asset")
                layout_bytes = asset[header + 4:header + 4 + length]
            elif kind == 128 and name == "WorldMapFont":
                font = read_font(asset[header:start + size])
            elif kind == 28 and TEXTURE_NAME.fullmatch(name):
                _, width, height, _, _, texture_format, mip_count = struct.unpack_from("<7I", asset, header)
                end = start + size
                path = asset.rfind(STREAM_NAME, max(header, end - 80), end)
                if path < header + STREAM.size or mip_count != 1:
                    raise ValueError(f"Unsupported texture storage for {name}")
                position, length, path_size = STREAM.unpack_from(asset, path - STREAM.size)
                if path_size != len(STREAM_NAME) or name in textures:
                    raise ValueError(f"Unexpected resource reference for {name}")
                textures[name] = Texture(width, height, texture_format, position, length)
    if layout_bytes is None or font is None:
        raise ValueError("Could not locate WorldMapLayout and WorldMapFont")
    return layout_bytes, font, textures


def terrain_names(layout, textures):
    return [next((name for name in (f"WorldMap_{x}_{y}", f"WorldMap_L0_{x}_{y}") if name in textures),
                 f"WorldMap_{x}_{y}")
            for y in range(layout["rows"]) for x in range(layout["columns"])]


def texture_bytes(stream, texture):
    stream.seek(texture.offset)
    data = stream.read(texture.length)
    if len(data) != texture.length:
        raise ValueError("A streamed map texture is incomplete")
    return data


def manifest_for(version, layout_bytes, font, textures, stream):
    layout = json.loads(layout_bytes)
    width, height, side, columns, rows = (layout[key] for key in ("width", "height", "tileSize", "columns", "rows"))
    if not all(isinstance(value, int) and value > 0 for value in (width, height, side, columns, rows)) or (
        columns != (width + side - 1) // side or rows != (height + side - 1) // side
    ):
        raise ValueError("The client map has an unsupported tile grid")
    names = terrain_names(layout, textures)
    paint = layout["paint"]["levels"][0]
    used = set(names) | {paint} | {zone["mask"] for zone in layout["zones"]}
    used.update(place["emblem"] for place in layout["strongholds"])
    used.update(item["image"] for layer in ("ships", "skulls") for item in layout[layer])
    used.add(layout["safeZone"]["image"])
    missing = used - textures.keys()
    if missing:
        raise ValueError("Missing map textures: " + ", ".join(sorted(missing)))
    fingerprint = hashlib.sha256(layout_bytes)
    fingerprint.update(font)
    for name in sorted(used):
        texture = textures[name]
        fingerprint.update(name.encode("utf-8") + b"\0")
        fingerprint.update(struct.pack("<3I", *texture[:3]))
        fingerprint.update(texture_bytes(stream, texture))
    digest = fingerprint.hexdigest()
    manifest = {key: layout[key] for key in ("width", "height", "tileSize", "columns", "rows")}
    manifest.update(clientVersion=version, sourceHash=digest,
                    bounds={key: layout[key] for key in ("minX", "maxX", "minZ", "maxZ")})
    return manifest


def render(layout, textures, font_bytes, stream):
    # The read-only patch check does not need these rendering dependencies.
    import numpy as np
    import texture2ddecoder as decoder
    from PIL import Image, ImageColor, ImageDraw, ImageFont, ImageOps

    formats = {25: decoder.decode_bc7, 26: decoder.decode_bc4, 27: decoder.decode_bc5,
               10: decoder.decode_bc1, 12: decoder.decode_bc3}
    resample = Image.Resampling.BICUBIC

    def decode(name):
        texture = textures[name]
        if texture.format not in formats:
            raise ValueError(f"Unsupported map texture format {texture.format} for {name}")
        pixels = formats[texture.format](texture_bytes(stream, texture), texture.width, texture.height)
        return Image.frombytes("RGBA", texture[:2], pixels, "raw", "BGRA")

    width, height, tile_size = (layout[key] for key in ("width", "height", "tileSize"))
    x_scale = width / (layout["maxX"] - layout["minX"])
    z_scale = height / (layout["maxZ"] - layout["minZ"])
    board = Image.new("RGBA", (width, height), layout["paper"])

    def place(x, z, size):
        return (round((x - layout["minX"]) * x_scale - size[0] / 2),
                round((layout["maxZ"] - z) * z_scale - size[1] / 2))

    def scaled_size(world_width, world_height):
        return max(1, round(world_width * x_scale)), max(1, round(world_height * z_scale))

    for index, name in enumerate(terrain_names(layout, textures)):
        left, top = index % layout["columns"] * tile_size, index // layout["columns"] * tile_size
        tile = ImageOps.flip(decode(name))
        board.alpha_composite(tile, (left, top))

    paint = ImageOps.flip(decode(layout["paint"]["levels"][0]))
    board.alpha_composite(paint.resize(board.size, resample))
    atlases = {}
    for zone in layout["zones"]:
        name = zone["mask"]
        if name not in atlases:
            atlases[name] = decode(name)
        atlas = atlases[name]
        u, v = round(zone["maskU"] * atlas.width), round(zone["maskV"] * atlas.height)
        mask_width = round(zone["maskUWidth"] * atlas.width)
        mask_height = round(zone["maskVHeight"] * atlas.height)
        if not (0 <= u < u + mask_width <= atlas.width and 0 <= v < v + mask_height <= atlas.height):
            raise ValueError(f"Zone mask is out of bounds for {zone['name']}")
        mask = ImageOps.flip(atlas.crop((u, v, u + mask_width, v + mask_height)))
        size = scaled_size(zone["width"], zone["height"])
        mask = np.array(mask.resize(size, resample), dtype=np.float32) / 255
        # The red mask covers the zone and emphasizes its outline. Green marks buildings.
        cover = mask[:, :, 0]
        buildings = mask[:, :, 1]
        rgb = np.array(ImageColor.getrgb(zone["color"]), dtype=np.float32)
        edge = np.maximum(0, (cover - 0.65) / 0.35)
        color = np.clip(rgb[None, None, :] * (1 - 0.35 * edge[:, :, None]), 0, 255)
        overlay = np.empty((*cover.shape, 4), dtype=np.uint8)
        overlay[:, :, :3] = color.astype(np.uint8)
        overlay[:, :, 3] = np.round(cover * 255).astype(np.uint8)
        anchor = place(zone["x"], zone["z"], size)
        board.alpha_composite(Image.fromarray(overlay), anchor)
        ink = Image.new("RGBA", size, layout["ink"])
        building_alpha = buildings * layout["buildingFillInk"] + np.maximum(0, (buildings - 0.5) * 2) * (
            layout["buildingLineInk"] - layout["buildingFillInk"])
        ink.putalpha(Image.fromarray(np.round(building_alpha * 255).astype(np.uint8)))
        board.alpha_composite(ink, anchor)

    def draw_art(name, x, z, world_width, world_height):
        size = scaled_size(world_width, world_height)
        art = ImageOps.flip(decode(name)).resize(size, resample)
        board.alpha_composite(art, place(x, z, size))

    for item in (*layout["ships"], *layout["skulls"], layout["safeZone"]):
        draw_art(item["image"], item["x"], item["z"], item["width"], item["height"])

    def draw_label(text, x, z, font_size, along, angle=0):
        font = ImageFont.truetype(io.BytesIO(font_bytes), max(8, round(font_size * x_scale)))
        lines = [""]
        for word in text.split():
            candidate = f"{lines[-1]} {word}".strip()
            if lines[-1] and font.getlength(candidate) > along * x_scale:
                lines.append(word)
            else:
                lines[-1] = candidate
        text = "\n".join(lines)
        measure = ImageDraw.Draw(Image.new("L", (1, 1)))
        stroke = max(1, round(font.size / 18))
        spacing = max(0, round(font.size / 11))
        left, top, right, bottom = measure.multiline_textbbox((0, 0), text, font, spacing=spacing,
                                                              stroke_width=stroke, align="center")
        if right <= left or bottom <= top:
            return
        label = Image.new("RGBA", (math.ceil(right - left) + 2, math.ceil(bottom - top) + 2))
        ImageDraw.Draw(label).multiline_text((1 - left, 1 - top), text, layout["ink"], font,
                                               spacing=spacing, align="center", stroke_width=stroke,
                                               stroke_fill=(236, 238, 232, 175))
        if angle:
            label = label.rotate(angle, resample=resample, expand=True)
        board.alpha_composite(label, place(x, z, label.size))

    for zone in layout["zones"]:
        if zone["label"]:
            label = zone["label"]
            draw_label(zone["name"], label["x"], label["z"], label["fontSize"], label["along"], label["angle"])
    for place_data in layout["strongholds"]:
        side = place_data["emblemSide"]
        draw_art(place_data["emblem"], place_data["x"], place_data["z"], side, side)
        draw_label(place_data["faction"], place_data["nameX"], place_data["nameZ"],
                   place_data["nameAcross"] * 0.71, place_data["nameAlong"])
    return board.convert("RGB")


def write_map(board, manifest):
    OUTPUT.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".map-export-", dir=OUTPUT) as temporary:
        staging = Path(temporary)
        images = staging / "images"
        images.mkdir()
        tile_size = manifest["tileSize"]
        for y in range(manifest["rows"]):
            for x in range(manifest["columns"]):
                left, top = x * tile_size, y * tile_size
                tile = board.crop((left, top, min(left + tile_size, board.width), min(top + tile_size, board.height)))
                tile.save(images / f"{x}-{y}.webp", quality=89, method=4)
        board.thumbnail((1280, 1280))
        board.save(images / "overview.webp", quality=86, method=4)
        expected = {path.name for path in images.iterdir()}
        for path in OUTPUT.glob("*.webp"):
            if path.name not in expected:
                path.unlink()
        for path in images.iterdir():
            path.replace(OUTPUT / path.name)
        for path in OUTPUT.iterdir():
            if path.is_dir() and re.fullmatch(r"\d+(?:\.\d+)+-[a-f0-9]{12}", path.name):
                shutil.rmtree(path)
        candidate = staging / "manifest.json"
        candidate.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8", newline="\n")
        candidate.replace(OUTPUT / "manifest.json")


def review_map(package, version, args):
    data_dir = package / "PersistOnlineClient_Data"
    layout_bytes, font, textures = read_assets(data_dir)
    with (data_dir / "resources.assets.resS").open("rb") as stream:
        manifest = manifest_for(version, layout_bytes, font, textures, stream)
        layout = json.loads(layout_bytes)
        print(f"Client {version}: {manifest['width']} x {manifest['height']}, "
              f"{len(layout['zones'])} zones, {len(layout['strongholds'])} strongholds")
        current_path = OUTPUT / "manifest.json"
        current = json.loads(current_path.read_text(encoding="utf-8")) if current_path.is_file() else None
        if current == manifest:
            expected = {f"{x}-{y}.webp" for y in range(manifest["rows"]) for x in range(manifest["columns"])}
            expected.add("overview.webp")
            missing = expected - {file.name for file in OUTPUT.glob("*.webp") if file.is_file()}
            if missing:
                print(f"Map artwork: web export needs {len(missing)} generated images")
            else:
                print("Map artwork: matches the web export")
        else:
            print("Map artwork: web export needs review")
        if args.export:
            try:
                board = render(layout, textures, font, stream)
            except ImportError as error:
                raise ValueError("Install Pillow, NumPy, and texture2ddecoder to export the map") from error
            write_map(board, manifest)
            print(f"Exported overview and {manifest['rows'] * manifest['columns']} detail tiles to images/world-map/")
