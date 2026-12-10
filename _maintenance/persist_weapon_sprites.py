"""Verify and render the full-texture inventory sprites used by active weapons."""

import hashlib
import io
import mmap
import struct
from typing import NamedTuple

from persist_localization import aligned_string, serialized_objects
from persist_world_map import STREAM, STREAM_NAME, Texture, texture_bytes


SPRITE_LINKS_OFFSET = 84
SPRITE_TEXTURE_RECT_OFFSET = 348
DXT5 = 12


class SpriteSource(NamedTuple):
    texture: Texture
    pixels: bytes

    def fingerprint(self):
        digest = hashlib.sha256(struct.pack("<3I", *self.texture[:3]))
        digest.update(self.pixels)
        return digest.hexdigest()


def sprite_texture(payload):
    # Unity 6 full-texture sprites have no atlas, split alpha or secondary textures.
    atlas_tags, atlas_file, atlas, texture_file, texture, alpha_file, alpha, secondary = (
        struct.unpack_from("<iiqiqiqi", payload, SPRITE_LINKS_OFFSET)
    )
    x, y, width, height = struct.unpack_from("<4f", payload)
    texture_rect = struct.unpack_from("<4f", payload, SPRITE_TEXTURE_RECT_OFFSET)
    offsets_and_packing = struct.unpack_from("<4fI", payload, SPRITE_TEXTURE_RECT_OFFSET + 16)
    if (any((atlas_tags, atlas_file, atlas, texture_file, alpha_file, alpha, secondary, x, y))
            or not texture or texture_rect != (x, y, width, height)
            or offsets_and_packing != (0, 0, -1, -1, 0)):
        raise ValueError("Unsupported atlas, texture rectangle or sprite packing")
    return texture, width, height


def inventory_texture(payload):
    _, width, height, image_size, _, texture_format, mip_count = struct.unpack_from("<7I", payload)
    path = payload.rfind(STREAM_NAME)
    if path < STREAM.size or mip_count != 1 or texture_format != DXT5:
        raise ValueError("Expected one streamed DXT5 texture level")
    position, length, path_size = STREAM.unpack_from(payload, path - STREAM.size)
    expected_size = ((width + 3) // 4) * ((height + 3) // 4) * 16
    if (not width or not height or path_size != len(STREAM_NAME)
            or length != image_size or length != expected_size):
        raise ValueError("Invalid streamed inventory texture size")
    return Texture(width, height, texture_format, position, length)


def read_sprite_sources(data, pointers):
    """Resolve each weapon's Sprite and Texture2D against the local resource file."""
    problems = {key: "No local inventory sprite pointer"
                for key, (file_id, path) in pointers.items() if file_id != 0 or not path}
    wanted = {path for key, (_, path) in pointers.items() if key not in problems}
    sprites = {}
    textures = {}
    with (data / "resources.assets").open("rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as assets:
        for path, offset, length in serialized_objects(assets, class_id=213):
            if path in wanted:
                reader = io.BytesIO(assets[offset:offset + length])
                label = aligned_string(reader)
                try:
                    sprites[path] = label, sprite_texture(reader.read())
                except (ValueError, struct.error) as error:
                    sprites[path] = label, str(error)
        wanted_textures = {item[0] for _, item in sprites.values() if not isinstance(item, str)}
        for path, offset, length in serialized_objects(assets, class_id=28):
            if path in wanted_textures:
                reader = io.BytesIO(assets[offset:offset + length])
                label = aligned_string(reader)
                try:
                    textures[path] = label, inventory_texture(reader.read())
                except (ValueError, struct.error) as error:
                    textures[path] = label, str(error)

    sources = {}
    with (data / STREAM_NAME.decode("ascii")).open("rb") as stream:
        for key, (_, path) in pointers.items():
            if key in problems:
                continue
            try:
                label, link = sprites.get(path, ("", "Inventory Sprite record is missing"))
                if isinstance(link, str):
                    raise ValueError(link)
                texture_id, width, height = link
                texture_label, texture = textures.get(texture_id, ("", "Sprite texture is missing"))
                if isinstance(texture, str):
                    raise ValueError(texture)
                if label != texture_label or (width, height) != texture[:2]:
                    raise ValueError("Sprite and texture name or dimensions differ")
                sources[key] = SpriteSource(texture, texture_bytes(stream, texture))
            except ValueError as error:
                problems[key] = str(error)
    return sources, problems


def render_sprite(source):
    try:
        from PIL import Image
    except ImportError as error:
        raise ValueError("Install Pillow to export weapon sprites") from error

    width, height = source.texture[:2]
    # Wrap the client's BC3 blocks in a DDS header for Pillow's DXT5 decoder.
    header = struct.pack("<4s7I44xII4s20xI16x", b"DDS ", 124, 0x81007,
                         height, width, len(source.pixels), 0, 1, 32, 4, b"DXT5", 0x1000)
    with Image.open(io.BytesIO(header + source.pixels)) as image:
        sprite = image.transpose(Image.Transpose.FLIP_TOP_BOTTOM)
    bounds = sprite.getchannel("A").getbbox()
    if bounds is None:
        raise ValueError("Inventory sprite is fully transparent")
    sprite = sprite.crop(bounds)
    sprite.thumbnail((384, 192), Image.Resampling.LANCZOS)
    output = io.BytesIO()
    sprite.save(output, format="WEBP", lossless=True, method=6)
    return output.getvalue(), sprite.size
