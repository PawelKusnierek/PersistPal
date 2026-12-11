"""Render small catalog previews from the local client's models and UI sprites."""

import hashlib
import json
import mmap
import struct
from functools import lru_cache
from pathlib import Path
from types import SimpleNamespace

import numpy as np
from PIL import Image
from UnityPy.enums import ClassIDType
from UnityPy.enums.BuildTarget import BuildTarget
from UnityPy.files.ObjectReader import ObjectReader
from UnityPy.helpers.MeshHelper import MeshHandler
from UnityPy.helpers.UnityVersion import UnityVersion
from UnityPy.streams import EndianBinaryReader

from persist_localization import serialized_object_table, serialized_objects
from persist_world_map import read_assets


SIZE = 160
ICONS = {"zombies": "zombie", "mutants": "mutant", "animals": "animal", "npcs": "npc"}


class ClientAssets:
    """Supply UnityPy with individual objects without loading the complete world."""

    def __init__(self, data, file, content):
        self.content = content
        _, self.classes, self.data_start, self.object_start, self.count = serialized_object_table(content)
        self.reader = EndianBinaryReader(file, endian="<")
        self.version = UnityVersion.from_str(content[48:content.find(b"\0", 48)].decode())
        self.target_platform = BuildTarget.StandaloneWindows64
        self.header = SimpleNamespace(version=22)
        self.objects = self
        self.environment = self
        self.ref_types = []
        self.resources = {}
        self.data = data

    def get_cab(self, name):
        return self.resources.get(Path(name).name.lower())

    def load_dependencies(self, names):
        for name in names:
            path = self.data / Path(name).name
            if path.is_file() and path.name.lower() not in self.resources:
                self.resources[path.name.lower()] = EndianBinaryReader(str(path))

    @lru_cache(maxsize=2048)
    def __getitem__(self, path_id):
        if not 0 < path_id <= self.count:
            raise ValueError(f"Unknown Unity object {path_id}")
        position = self.object_start + 24 * (path_id - 1)
        actual, offset, size, kind = struct.unpack_from("<qQII", self.content, position)
        if actual != path_id:
            raise ValueError("The resources object table is no longer sequential")
        class_id = self.classes[kind]
        return ObjectReader(self, self.reader, path_id, kind, None, class_id,
                            ClassIDType(class_id), self.data_start + offset, size, None, None)

    def close(self):
        self.__getitem__.cache_clear()
        for resource in self.resources.values():
            resource.stream.close()


def model_meshes(game_object):
    for component in game_object.m_Component:
        pointer = component.component
        if not pointer or pointer.file_id:
            continue
        if pointer.type in (ClassIDType.SkinnedMeshRenderer, ClassIDType.MeshFilter):
            renderer = pointer.read()
            if renderer.m_Mesh and not renderer.m_Mesh.file_id:
                yield renderer.m_Mesh.path_id
        elif pointer.type == ClassIDType.Transform:
            for child in pointer.read().m_Children:
                if child and not child.file_id:
                    yield from model_meshes(child.read().m_GameObject.read())


def frame_mesh(assets, mesh_ids, category):
    meshes = [assets[mesh_id].read() for mesh_id in mesh_ids]
    mesh = max(meshes, key=lambda value: value.m_VertexData.m_VertexCount)
    geometry = MeshHandler(mesh)
    geometry.process()
    vertices = np.asarray(geometry.m_Vertices)
    normals = np.asarray(geometry.m_Normals)
    triangles = [triangle for group in geometry.get_triangles() for triangle in group]
    if not triangles or normals.shape != vertices.shape:
        raise ValueError("Model has no renderable triangle mesh")

    # These client meshes use Z as up and face the negative Y direction in bind pose.
    direction = np.array([-.64, -.75, .2]) if category == "animals" else np.array([-.35, -.91, .21])
    direction /= np.linalg.norm(direction)
    right = np.cross([0, 0, 1], direction)
    right /= np.linalg.norm(right)
    up = np.cross(direction, right)
    projected = vertices @ np.array([right, -up, direction]).T
    bounds = projected[:, :2]
    scale = (SIZE - 16) / np.ptp(bounds, axis=0).max()
    projected[:, :2] = (bounds - (bounds.min(axis=0) + bounds.max(axis=0)) / 2) * scale + SIZE / 2
    light = np.array([-.38, -.75, .54])
    illumination = .32 + .68 * np.clip(normals @ light, 0, 1)
    pixels = np.zeros((SIZE, SIZE, 4), dtype=np.uint8)
    depth = np.full((SIZE, SIZE), -np.inf)
    shade = np.array([198, 208, 222])
    for triangle in triangles:
        p, q, r = projected[list(triangle)]
        left, top = np.maximum(0, np.floor(np.minimum(np.minimum(p, q), r)[:2])).astype(int)
        right_edge, bottom = np.minimum(SIZE, np.ceil(np.maximum(np.maximum(p, q), r)[:2])).astype(int)
        if left >= right_edge or top >= bottom:
            continue
        edge1, edge2 = q - p, r - p
        area = edge1[0] * edge2[1] - edge1[1] * edge2[0]
        if abs(area) < 1e-8:
            continue
        dy, dx = np.ogrid[top:bottom, left:right_edge]
        dx, dy = dx + .5 - p[0], dy + .5 - p[1]
        v = (dx * edge2[1] - dy * edge2[0]) / area
        w = (edge1[0] * dy - edge1[1] * dx) / area
        u = 1 - v - w
        region = depth[top:bottom, left:right_edge]
        z = u * p[2] + v * q[2] + w * r[2]
        visible = (u >= 0) & (v >= 0) & (w >= 0) & (z > region)
        region[visible] = z[visible]
        values = (u * illumination[triangle[0]] + v * illumination[triangle[1]]
                  + w * illumination[triangle[2]])
        rgb = (values[visible, None] * shade).astype(np.uint8)
        pixels[top:bottom, left:right_edge][visible] = np.column_stack((rgb, np.full(len(rgb), 255)))
    return Image.fromarray(pixels)


def store_image(image, destination):
    image = image.convert("RGBA")
    image.thumbnail((SIZE, SIZE), Image.Resampling.LANCZOS)
    checksum = hashlib.sha256(image.tobytes()).hexdigest()[:16]
    filename = f"{checksum}.webp"
    image.save(destination / filename, lossless=True, method=6)
    return filename


def icon_ids(content, wanted):
    found = {}
    for path, offset, size in serialized_objects(content, 28):
        length, = struct.unpack_from("<I", content, offset)
        if length > min(16, size - 4):
            continue
        name = content[offset + 4:offset + 4 + length].decode("utf-8", errors="replace")
        if name in wanted:
            found[name] = path
    return found


def export_enemy_art(package, groups, pointers, destination):
    destination.mkdir(parents=True, exist_ok=True)
    data = package / "PersistOnlineClient_Data"
    layout, _, _ = read_assets(data)
    emblems = {item["faction"]: item["emblem"] for item in json.loads(layout)["strongholds"]}
    icons, entries, cached, unresolved = {}, {}, {}, []
    with (data / "resources.assets").open("rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as content:
        assets = ClientAssets(data, file, content)
        try:
            ids = icon_ids(content, set(ICONS.values()) | set(emblems.values()))
            faction_icons = {faction: store_image(assets[ids[name]].read().image, destination)
                             for faction, name in emblems.items()}
            for category, name in ICONS.items():
                icons[category] = store_image(assets[ids[name]].read().image, destination)
            for group in groups:
                for entry in group["entries"]:
                    ident = entry["id"]
                    category = entry["category"].lower()
                    portrait, model = pointers[ident]
                    try:
                        if portrait:
                            key = ("sprite", portrait)
                            if key not in cached:
                                cached[key] = store_image(assets[portrait].read().image, destination)
                            entries[ident] = cached[key]
                        elif model:
                            meshes = tuple(model_meshes(assets[model].read()))
                            key = (category, meshes)
                            if key not in cached:
                                cached[key] = store_image(frame_mesh(assets, meshes, category), destination)
                            entries[ident] = cached[key]
                    except (ValueError, KeyError, TypeError, AttributeError, IndexError, OSError):
                        unresolved.append(entry["name"])
            skull = assets[ids[ICONS["zombies"]]].read().image.convert("RGBA")
            skull.thumbnail((40, 40), Image.Resampling.LANCZOS)
            nav_icon = Image.new("RGBA", skull.size, "#ffd1d9")
            nav_icon.putalpha(skull.getchannel("A"))
            nav_icon.save(destination / "navigation.webp", lossless=True)
        finally:
            assets.close()
    return {"categoryIcons": icons, "factionIcons": faction_icons, "entries": entries}, unresolved
