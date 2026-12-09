"""Read modifier categories and the item-type dispatch from the Windows client."""

import io
import mmap
import re
import struct
from collections import defaultdict
from typing import NamedTuple

from persist_localization import (
    aligned_string, c_string, read_exact, serialized_object_table, serialized_objects, unpack,
)
from persist_mod_values import maximum_values


# Supported IL2CPP metadata layout from Unity 6000.3 (version 39).
TYPE = struct.Struct("<5IHI8I8HII")
METHOD = struct.Struct("<IHIIIHI4H")
FIELD = struct.Struct("<III")
IMAGE = struct.Struct("<IIHIHIIIII")
MOD_TRAILER = struct.Struct("<I" + "iq" * 6 + "III")

# GetAvailableModsForItem uses an x64 jump table indexed by ItemType. Recognize
# the instruction sequence before reading its bounds and address; file offsets
# and jump destinations can move between builds.
ITEM_DISPATCH = re.compile(
    rb"\x48\x63\x43\x30\x83\xf8(.)\x77(.)\x48\x8d\x15(.{4})"
    rb"\x8b\x8c\x82(.{4})\x48\x03\xca\xff\xe1", re.DOTALL,
)
POOL_BRANCH = re.compile(rb"\x33\xc9\xe8.{4}\x48\x85\xc0\x74.\x48\x8b\x58(.)", re.DOTALL)
POOL_GETTER = re.compile(rb"\x48\x8b\x7b(.)\x48\x85\xff", re.DOTALL)

SITE_SLOT = {"Weapon": "Weapons", "Helmet": "Head", "Boots": "Boots", "Pants": "Pants",
             "Chest": "Chest", "Shoulders": "Shoulders", "Wrists": "Wrists", "Gloves": "Gloves"}


class ModifierRecord(NamedTuple):
    category: int
    tier_graphs: tuple[int | None, ...]
    value_format: int


def only_match(pattern, content, label):
    matches = list(pattern.finditer(content))
    if len(matches) != 1:
        raise ValueError(f"Unsupported compiled layout for {label}")
    return matches[0]


def client_slot_pools(package, data_dir):
    metadata = (data_dir / "il2cpp_data/Metadata/global-metadata.dat").read_bytes()
    if struct.unpack_from("<II", metadata) != (0xFAB11BAF, 39):
        raise ValueError("Unsupported IL2CPP metadata version for modifier slots")

    def section(index, expected_size=None):
        start, size, count = struct.unpack_from("<III", metadata, 8 + 12 * index)
        if start + size > len(metadata) or (expected_size and size != count * expected_size):
            raise ValueError(f"Unsupported IL2CPP metadata section {index}")
        return metadata[start:start + size]

    strings = section(2)

    def name(index):
        return strings[index:strings.index(0, index)].decode("utf-8")

    type_defs = section(19, TYPE.size)
    images = [image for image in IMAGE.iter_unpack(section(20, IMAGE.size))
              if name(image[0]) == "Assembly-CSharp.dll"]
    if len(images) != 1:
        raise ValueError("Could not uniquely resolve the Assembly-CSharp metadata")
    first_type, type_count = images[0][2:4]
    assembly_types = type_defs[first_type * TYPE.size:(first_type + type_count) * TYPE.size]
    type_records = {name(record[0]): record for record in TYPE.iter_unpack(assembly_types)
                    if name(record[1]) == ""}
    field_defs = section(11, FIELD.size)
    default_defs = {field: offset for field, _, offset in FIELD.iter_unpack(section(7, FIELD.size))}
    defaults = section(8)
    method_defs = section(5, METHOD.size)

    def enum_values(type_name):
        record = type_records[type_name]
        values = {}
        for field in range(record[7], record[7] + record[17]):
            label = name(FIELD.unpack_from(field_defs, field * FIELD.size)[0])
            if label == "value__":
                continue
            encoded = defaults[default_defs[field]]
            if encoded >= 128 or encoded & 1:
                raise ValueError(f"Unexpected enum encoding for {type_name}")
            values[encoded >> 1] = label
        return values

    def method_rid(type_name, method_name):
        record = type_records[type_name]
        for index in range(record[8], record[8] + record[15]):
            method = METHOD.unpack_from(method_defs, index * METHOD.size)
            if name(method[0]) == method_name and method[6] >> 24 == 6 and method[-1] == 0:
                return method[6] & 0xFFFFFF
        raise ValueError(f"Missing {type_name}.{method_name} in the client metadata")

    item_types = enum_values("ItemType")
    mod_types = enum_values("ModType")
    dispatch = method_rid("CharacterDataInventoryItem", "GetAvailableModsForItem")
    getters = {method_rid("ResourceManager", f"GetRandom{label}Mod"): category
               for category, label in mod_types.items()}
    with (package / "GameAssembly.dll").open("rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as pe:
        groups = read_item_dispatch(pe, item_types, dispatch, getters)
    return groups


def read_item_dispatch(pe, item_types, dispatch, getters):
    header, = struct.unpack_from("<I", pe, 0x3C)
    if pe[:2] != b"MZ" or pe[header:header + 6] != b"PE\0\0\x64\x86":
        raise ValueError("Modifier slot decoding needs the x64 Windows GameAssembly")
    count, = struct.unpack_from("<H", pe, header + 6)
    opt_size, = struct.unpack_from("<H", pe, header + 20)
    image_base, = struct.unpack_from("<Q", pe, header + 48)
    section_start = header + 24 + opt_size
    sections = [struct.unpack_from("<III", pe, section_start + i * 40 + 12) for i in range(count)]

    def file_offset(rva):
        for start, size, raw in sections:
            if start <= rva < start + size:
                return raw + rva - start
        raise ValueError("Modifier lookup address is outside the Windows client image")

    module_name = pe.find(b"\0Assembly-CSharp.dll\0") + 1
    string_va = next((image_base + rva + module_name - raw for rva, size, raw in sections
                      if raw <= module_name < raw + size), None)
    if string_va is None:
        raise ValueError("The Windows client has no Assembly-CSharp code module")
    module_refs = [match.start() for match in re.finditer(re.escape(struct.pack("<Q", string_va)), pe)
                   if match.start() % 8 == 0]
    if len(module_refs) != 1:
        raise ValueError("Could not uniquely resolve the Windows client code module")
    method_count, method_table = struct.unpack_from("<QQ", pe, module_refs[0] + 8)
    table_offset = file_offset(method_table - image_base)

    def method_start(rid):
        if not 0 < rid <= method_count:
            raise ValueError("Modifier lookup method is missing from the code module")
        address, = struct.unpack_from("<Q", pe, table_offset + 8 * (rid - 1))
        return address - image_base

    fields = {}
    for rid, category in getters.items():
        start = file_offset(method_start(rid))
        field = only_match(POOL_GETTER, pe[start:start + 128], "random modifier pool selection")[1][0]
        fields[field] = category
    if len(fields) != len(getters):
        raise ValueError("Multiple modifier pools use the same resource field")

    start = method_start(dispatch)
    offset = file_offset(start)
    match = only_match(ITEM_DISPATCH, pe[offset:offset + 256], "item-type lookup")
    last_type, default_jump, image_displacement, jump_table = match.groups()
    if start + match.end(3) + int.from_bytes(image_displacement, "little", signed=True) != 0:
        raise ValueError("The item-type jump table does not use the image base")
    default_rva = start + match.end(2) + int.from_bytes(default_jump, "little", signed=True)
    jump_offset = file_offset(int.from_bytes(jump_table, "little"))
    groups = defaultdict(list)
    for item_value in range(last_type[0] + 1):
        slot = item_types[item_value]
        target, = struct.unpack_from("<I", pe, jump_offset + 4 * item_value)
        if target == default_rva:
            continue
        target_offset = file_offset(target)
        branch = POOL_BRANCH.match(pe[target_offset:target_offset + 16])
        if branch is None or branch[1][0] not in fields or slot not in SITE_SLOT:
            raise ValueError(f"Unrecognized modifier pool for item type {slot}")
        groups[fields[branch[1][0]]].append(SITE_SLOT[slot])
    if groups.keys() != set(fields.values()):
        raise ValueError("An item modifier pool has no equipment slots")
    return {category: sorted(slots) for category, slots in groups.items()}


def serialized_modifiers(data_dir):
    script_names = {b"Mod", b"FloatIntLookUpVariable"}
    with (data_dir / "globalgamemanagers.assets").open("rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as scripts:
        script_ids = {}
        for path_id, offset, size in serialized_objects(scripts, class_id=115):
            length, = struct.unpack_from("<I", scripts, offset)
            if length > min(32, size - 4):
                continue
            name = scripts[offset + 4:offset + 4 + length]
            if name in script_names:
                if name in script_ids:
                    raise ValueError(f"Duplicate {name.decode()} script in globalgamemanagers.assets")
                script_ids[name] = path_id
    if script_ids.keys() != script_names:
        raise ValueError("Missing modifier scripts in globalgamemanagers.assets")

    records = {}
    graphs = {}
    with (data_dir / "resources.assets").open("rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as assets:
        script_file, reference_count = modifier_script_file(assets)
        for path_id, offset, size in serialized_objects(assets, class_id=114):
            if size < 32:
                continue
            file_id, script_id = struct.unpack_from("<iq", assets, offset + 16)
            if file_id != script_file or script_id not in script_ids.values():
                continue
            body = io.BytesIO(assets[offset + 28:offset + size])
            label = aligned_string(body)
            payload = body.read()
            if script_id == script_ids[b"FloatIntLookUpVariable"]:
                graphs[path_id] = payload
                continue
            # The Mod record ends in modType, six effect/value pointers and three format fields.
            if len(payload) < MOD_TRAILER.size:
                raise ValueError(f"Incomplete modifier record {label}")
            keys = set(re.findall(rb"mod_[a-z0-9_]+", payload[:-MOD_TRAILER.size]))
            plain = [key for key in keys if not key.endswith(b"_description")]
            if len(plain) != 1 or keys != {plain[0], plain[0] + b"_description"}:
                raise ValueError(f"Could not resolve localization keys for modifier record {label}")
            trailer = MOD_TRAILER.unpack_from(payload, len(payload) - MOD_TRAILER.size)
            if any(not 0 <= file_id <= reference_count for file_id in trailer[1:13:2]):
                raise ValueError(f"Unexpected effect/value pointers in modifier record {label}")
            key = plain[0].decode("ascii")
            if key in records:
                raise ValueError(f"Duplicate modifier record {key}")
            tier_graphs = tuple(path if pointer_file == 0 else None
                                for pointer_file, path in zip(trailer[7:13:2], trailer[8:13:2]))
            records[key] = ModifierRecord(trailer[0], tier_graphs, trailer[13])
    if not records:
        raise ValueError("No gameplay modifier records found in resources.assets")
    return records, graphs


def modifier_script_file(assets):
    stream, _, _, start, count = serialized_object_table(assets)
    stream.seek(start + count * 24)
    script_count, = unpack(stream, "<I")
    stream.seek(script_count * 12, io.SEEK_CUR)
    external_count, = unpack(stream, "<I")
    for file_id in range(1, external_count + 1):
        c_string(stream)
        read_exact(stream, 20)  # GUID and external file type
        if c_string(stream).rsplit("/", 1)[-1] == "globalgamemanagers.assets":
            return file_id, external_count
    raise ValueError("The modifier script file is missing from resources.assets references")


def installed_modifier_gameplay(package):
    data_dir = package / "PersistOnlineClient_Data"
    pools = client_slot_pools(package, data_dir)
    records, graphs = serialized_modifiers(data_dir)
    slots = {key: pools[record.category] for key, record in records.items()}
    values, unresolved = maximum_values(records, graphs)
    return slots, values, unresolved
