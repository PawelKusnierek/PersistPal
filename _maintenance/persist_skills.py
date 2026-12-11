"""Extract the Windows client's character skill trees from Unity gameplay assets."""

import io
import math
import mmap
import re
import struct
from collections import defaultdict

from persist_localization import aligned_string, read_exact, read_table, serialized_objects, unpack
from persist_mod_slots import modifier_script_file


VERIFIED_VERSION = "0.7.0.12"
TABLE = "skill"
RESOURCE_TYPES = {
    "SkillSpec", "SkillSystemSpec", "SkillSystemCategorySpec", "SkillKeywordSpec",
    "FloatIntLookUpVariable", "IntLookUpVariable",
}
ENHANCEMENT_TYPES = ("cooldown", "stamina", "impact", "specialization")
MANAGED_REFERENCES_END = struct.pack("<II", 2, 0)
TOOLTIP_TEXT_NODES = re.compile(
    rb"\x14\x00\x00\x00(?P<format>StringFormatModifier)\x0b\x00\x00\x00ScriptGraph\x00"
    rb"\x0b\x00\x00\x00ScriptGraph\x00|"
    rb"\x0f\x00\x00\x00AddTextModifier\x00\x0b\x00\x00\x00ScriptGraph\x00"
    rb"\x0f\x00\x00\x00Assembly-CSharp\x00"
)


def skill_resources(data):
    with (data / "globalgamemanagers.assets").open("rb") as file, mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as scripts:
        script_ids = {}
        for path_id, offset, size in serialized_objects(scripts, class_id=115):
            name = aligned_string(io.BytesIO(scripts[offset:offset + size]))
            if name in RESOURCE_TYPES:
                script_ids[path_id] = name
    if set(script_ids.values()) != RESOURCE_TYPES or len(script_ids) != len(RESOURCE_TYPES):
        raise ValueError("Could not uniquely resolve the skill resource scripts")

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
    if records.keys() != RESOURCE_TYPES:
        raise ValueError("One or more skill resource types have no records")
    return records


def english_skills(data):
    bundles = data / "StreamingAssets/aa/StandaloneWindows64"
    ids = read_table(bundles / "localization-assets-shared_assets_all.bundle", TABLE)
    text = read_table(bundles / "localization-string-tables-english(en)_assets_all.bundle", TABLE, "en")
    if ids.keys() != text.keys() or len(set(ids.values())) != len(ids):
        raise ValueError("Skill localization IDs differ or have duplicate keys")
    return ids, {key: text[entry] for entry, key in ids.items()}


def table_reference(reader, ids, allow_other_table=False):
    table = aligned_string(reader)
    entry, = unpack(reader, "<q")
    key = aligned_string(reader)
    read_exact(reader, 12)  # LocalizedString arguments and managed reference
    if table not in ("", TABLE) and not table.startswith("GUID:"):
        if allow_other_table:
            return ""
        raise ValueError(f"Unexpected skill localization table {table!r}")
    return ids.get(entry) or key


def localized_reference(reader, ids, allow_other_table=False):
    fallback = aligned_string(reader)
    return table_reference(reader, ids, allow_other_table) or fallback


def local_pointer(reader):
    file_id, path_id = unpack(reader, "<iq")
    if file_id != 0:
        raise ValueError("Unexpected external skill resource pointer")
    return path_id


def pointer_array(reader):
    count, = unpack(reader, "<i")
    if not 0 <= count <= (len(reader.getbuffer()) - reader.tell()) // 12:
        raise ValueError("Invalid skill pointer array length")
    return [local_pointer(reader) for _ in range(count)]


def read_skill(label, payload, ids, english, keywords):
    reader = io.BytesIO(payload)
    fallback = aligned_string(reader)
    key = localized_reference(reader, ids)
    skill_type, enhancer_type = unpack(reader, "<II")
    read_exact(reader, 24)  # Icon and specialization overlay pointers
    max_rank, required_points = unpack(reader, "<II")
    stamina, stamina_rank, cooldown, cooldown_rank = (local_pointer(reader) for _ in range(4))
    children = pointer_array(reader)
    parent = local_pointer(reader)
    custom_stamina, custom_cooldown = unpack(reader, "<II")
    local_pointer(reader)  # Cooldown trigger effect
    pointer_array(reader)  # Passive effects
    pointer_array(reader)  # Skill tags
    read_exact(reader, 4)  # Skill flags
    keyword_paths = pointer_array(reader)
    if skill_type > 2 or enhancer_type >= len(ENHANCEMENT_TYPES) or not max_rank:
        raise ValueError(f"Unexpected skill fields for {label}")
    kind = ("passive", "active", ENHANCEMENT_TYPES[enhancer_type])[skill_type]
    skill = {
        "id": label.removesuffix(".Skill"),
        "name": english.get(key) or fallback,
        "kind": kind,
        "maxRank": max_rank,
        "requiredTreePoints": required_points,
        "descriptionTemplates": description_templates(payload, ids, english),
    }
    if keyword_paths:
        skill["keywords"] = list(dict.fromkeys(keywords[pointer] for pointer in keyword_paths if pointer))
    return skill, children, parent, ((stamina, stamina_rank, custom_stamina), (cooldown, cooldown_rank, custom_cooldown))


def description_templates(payload, ids, english):
    # Format nodes also supply requirements and nested phrases for the tooltip graph.
    # Keep their templates in serialized order until the graph's output is evaluated.
    reader = io.BytesIO(payload)
    templates = []
    for match in TOOLTIP_TEXT_NODES.finditer(payload):
        if match.start() % 4:
            continue
        reader.seek(match.end())
        read_exact(reader, 4)
        aligned_string(reader)  # Graph node label
        read_exact(reader, 8)
        if not match["format"]:
            read_exact(reader, 124)  # Text presentation, parent and input fields
            mode, = unpack(reader, "<I")
            if mode != 1:  # The format node supplies the text when this input is dynamic.
                continue
        fallback = aligned_string(reader)
        if not match["format"]:
            read_exact(reader, 24)  # Dynamic string fields before the localized value
        key = table_reference(reader, ids)
        use_localized, = unpack(reader, "<I")
        localized = english.get(key) if use_localized else None
        template = (localized or fallback).strip()
        if template and template not in templates:
            templates.append(template)
    return templates


def read_tree(payload, skills, ids):
    reader = io.BytesIO(payload)
    category = local_pointer(reader)
    key = localized_reference(reader, ids)
    read_exact(reader, 12)  # Icon
    point_graph = local_pointer(reader)

    # The current UI arrays follow legacy rows and tier definitions of varying length.
    # Find the suffix using the known skill references and the empty reference registry.
    end = len(payload) - len(MANAGED_REFERENCES_END)
    if payload[end:] != MANAGED_REFERENCES_END:
        raise ValueError(f"Unexpected skill-building references for {key}")
    roles = {path: record[0]["kind"] for path, record in skills.items()}
    matches = []
    for start in range(reader.tell(), end - 20, 4):
        reader.seek(start)
        try:
            passives = pointer_array(reader)
            actives = pointer_array(reader)
            ultimate = local_pointer(reader)
        except (ValueError, struct.error):
            continue
        if (reader.tell() == end and passives and actives
                and len(set([*passives, *actives, ultimate])) == len(passives) + len(actives) + 1
                and all(roles.get(path) == "passive" for path in passives)
                and all(roles.get(path) == "active" for path in [*actives, ultimate])):
            matches.append((passives, actives, ultimate))
    if len(matches) != 1:
        raise ValueError(f"Could not uniquely resolve the skill arrays for {key}")
    return category, key, point_graph, *matches[0]


def lookup_table(payload, number_type):
    """Resolve the root integer-index lookup and its constant entries by managed reference ID."""
    reader = io.BytesIO(payload)
    root_reference = struct.unpack_from("<q", payload, 56)[0]
    reader.seek(84 if number_type == "Float" else 76)
    version, count = unpack(reader, "<II")
    if version != 2 or not 1 <= count <= len(payload) // 20:
        raise ValueError("Unsupported skill lookup reference registry")

    lookup_id = None
    values = {}
    indexes = {}
    for _ in range(count):
        ref_id, = unpack(reader, "<q")
        kind, namespace, assembly = (aligned_string(reader) for _ in range(3))
        if ref_id in (-1, -2) and (kind, namespace, assembly) == ("", "", ""):
            continue
        if (namespace, assembly) != ("ScriptGraph", "ScriptGraph"):
            raise ValueError(f"Unsupported skill lookup node {kind}")
        if kind == "ScriptGraphBlackboard":
            read_exact(reader, 64)
        elif kind == "ScriptGraphInt":
            mode, = unpack(reader, "<I")
            name = aligned_string(reader)
            read_exact(reader, 4)
            indexes[ref_id] = (mode, name)
        elif kind == f"ScriptGraph{number_type}Input":
            entry = read_exact(reader, 64 if number_type == "Float" else 56)
            mode, value = struct.unpack_from("<I" + ("f" if number_type == "Float" else "i"), entry, 24)
            if mode != 1 or not math.isfinite(value) or value < 0:
                raise ValueError("Skill lookup entry must be a nonnegative constant")
            values[ref_id] = value
        elif kind == f"{number_type}IndexLookUpModifier" and ref_id == root_reference:
            read_exact(reader, 16)
            use_object, args_mode, length = unpack(reader, "<III")
            if use_object or args_mode != 1 or not 1 <= length <= count:
                raise ValueError("Unsupported skill lookup argument array")
            lookup_id = unpack(reader, f"<{length}q")
            local_pointer(reader)  # External value table is unused in inline mode
            index_id, = unpack(reader, "<q")
            read_exact(reader, 48)
        else:
            raise ValueError(f"Unsupported skill lookup node {kind}")
    if reader.read(1) or lookup_id is None or indexes.get(index_id) != (0, "Index"):
        raise ValueError("Could not resolve the skill lookup index")
    return [values[ref] for ref in lookup_id]


def rank_values(skill, children, rank_source, graph_id, graphs, custom):
    if not graph_id:
        return None
    enhancer = next((child for child in children if child[0] == rank_source), None)
    if rank_source and enhancer is None:
        raise ValueError(f"Missing rank source for {skill['id']}")
    source = enhancer[1] if enhancer else skill
    first_rank = 0 if enhancer else 1
    expected_length = source["maxRank"] - first_rank + 1
    sentinel, *values = graphs[graph_id]
    if sentinel != 0 or len(values) != expected_length or custom not in (0, 1):
        raise ValueError(f"Unexpected rank table for {skill['id']}")
    return {"rankSource": source["id"], "firstRank": first_rank, "values": values, "customHandling": bool(custom)}


def installed_skills(package, version):
    data = package / "PersistOnlineClient_Data"
    resources = skill_resources(data)
    ids, english = english_skills(data)
    keywords = {}
    for path, (label, payload) in resources["SkillKeywordSpec"].items():
        key = localized_reference(io.BytesIO(payload), ids, allow_other_table=True)
        keywords[path] = english.get(key) or key or label

    skills = {path: read_skill(label, payload, ids, english, keywords)
              for path, (label, payload) in resources["SkillSpec"].items()}
    categories = {}
    for path, (_, payload) in resources["SkillSystemCategorySpec"].items():
        key = localized_reference(io.BytesIO(payload), ids)
        if not key.startswith("skill_category_") or payload[-8:] != MANAGED_REFERENCES_END:
            raise ValueError("Unexpected skill category fields")
        order, = struct.unpack_from("<i", payload, len(payload) - 12)
        categories[path] = (order, {"id": key.removeprefix("skill_category_"), "name": english[key], "trees": []})

    float_graphs = {}
    xp_curves = {}
    for _, payload in resources["SkillSystemSpec"].values():
        category, key, xp_path, passives, actives, ultimate = read_tree(payload, skills, ids)
        if category not in categories or not key.startswith("skill_system_"):
            raise ValueError(f"Unexpected skill tree {key}")
        xp_label, xp_payload = resources["IntLookUpVariable"][xp_path]
        if xp_label not in xp_curves:
            xp_curves[xp_label] = lookup_table(xp_payload, "Int")
        tree = {"id": key.removeprefix("skill_system_"), "name": english[key], "xpCurve": xp_label,
                "passives": [skills[path][0] for path in passives], "actives": []}
        for path in [*actives, ultimate]:
            skill, children, _, graphs = skills[path]
            row = {**skill}
            children = [(child, skills[child][0]) for child in children if child]
            if path == ultimate:
                row["kind"] = "ultimate"
            else:
                kinds = sorted(node["kind"] for _, node in children)
                if kinds != ["cooldown", "impact", "specialization", "specialization", "stamina"]:
                    raise ValueError(f"Unexpected enhancement slots for {skill['id']}")
                if any(skills[child][2] != path for child, _ in children):
                    raise ValueError(f"Unexpected enhancement parent for {skill['id']}")
                row["enhancers"] = [node for _, node in children if node["kind"] != "specialization"]
                row["specializations"] = [node for _, node in children if node["kind"] == "specialization"]
            for field, (graph_id, rank_source, custom) in zip(("staminaCost", "cooldownSeconds"), graphs):
                if graph_id and graph_id not in float_graphs:
                    float_graphs[graph_id] = lookup_table(resources["FloatIntLookUpVariable"][graph_id][1], "Float")
                row[field] = rank_values(skill, children, rank_source, graph_id, float_graphs, custom)
            if path == ultimate:
                tree["ultimate"] = row
            else:
                tree["actives"].append(row)
        categories[category][1]["trees"].append(tree)

    ordered = [category for _, category in sorted(categories.values(), key=lambda entry: (entry[0], entry[1]["id"]))]
    for category in ordered:
        category["trees"].sort(key=lambda tree: tree["name"])
    return {
        "schemaVersion": 1,
        "clientVersion": version,
        "pointCostPerRank": 1,
        "categories": ordered,
        "xpCurves": dict(sorted(xp_curves.items())),
    }
