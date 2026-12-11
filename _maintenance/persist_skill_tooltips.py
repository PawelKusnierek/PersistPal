"""Reproduce the installed client's skill descriptions and rank-dependent tooltip values."""

import io
import math
import mmap
import operator
import re
import struct
from dataclasses import dataclass
from functools import lru_cache

from persist_localization import aligned_string, read_exact, read_table, serialized_objects, unpack
from persist_mod_slots import modifier_script_file
from persist_skills import english_skills, localized_reference, lookup_table, pointer_array, skill_resources, table_reference


MANAGED_NODE = re.compile(
    rb"[\x01-\x80]\0\0\0([A-Za-z][A-Za-z0-9_<>.]{1,63})\x00{0,3}"
    rb"(?:\x0b\0\0\0ScriptGraph\0|\0\0\0\0)"
    rb"(?:\x0b\0\0\0ScriptGraph\0|\x0f\0\0\0Assembly-CSharp\0)"
)
TOKEN = re.compile(r"\{(\d+)\}")
RICH_TEXT = re.compile(r"<[^>]*>")
VALUE_TYPES = {
    "FloatIntLookUpVariable", "IntLookUpVariable", "ScriptGraphFloatObject", "ScriptGraphIntObject",
    "SkillObject", "Turret",
}
OPERATIONS = (operator.add, operator.sub, operator.mul, operator.truediv, min, max)
COMPARISONS = (operator.eq, operator.ne, operator.gt, operator.lt, operator.ge, operator.le)


class UnresolvedTooltip(ValueError):
    pass


@dataclass(frozen=True)
class RankIndex:
    skill: str


@dataclass(frozen=True)
class RankValues:
    skill: str
    values: tuple
    first_rank: int = 0


def integer(payload, offset=0):
    return struct.unpack_from("<i", payload, offset)[0]


def ref(payload, offset=0):
    return struct.unpack_from("<q", payload, offset)[0]


def pointer(payload, offset=0):
    file_id, path = struct.unpack_from("<iq", payload, offset)
    if file_id:
        raise UnresolvedTooltip("External tooltip resource")
    return path


def pointers(payload, offset):
    count = integer(payload, offset)
    if not 0 <= count <= (len(payload) - offset - 4) // 8:
        raise UnresolvedTooltip("Invalid tooltip argument array")
    return struct.unpack_from(f"<{count}q", payload, offset + 4)


def modifier_fields(payload):
    reader = io.BytesIO(payload)
    read_exact(reader, 4)
    aligned_string(reader)
    read_exact(reader, 8)
    return reader


def managed_nodes(payload):
    headers = []
    for match in MANAGED_NODE.finditer(payload):
        start = match.start()
        if start >= 8 and start % 4 == 0 and payload[start] == len(match[1]):
            headers.append((ref(payload, start - 8), match[1].decode("ascii"), start - 8, match.end()))
    ends = [header[2] for header in headers[1:]] + [len(payload)]
    return {path: (kind, payload[end:stop]) for (path, kind, _, end), stop in zip(headers, ends)}


def description_roots(payload, ids):
    reader = io.BytesIO(payload)
    aligned_string(reader)
    localized_reference(reader, ids)
    read_exact(reader, 88)  # Skill type through the cooldown rank-source pointer
    pointer_array(reader)  # Enhancements
    read_exact(reader, 32)  # Parent, custom handlers and cooldown trigger
    pointer_array(reader)  # Passive effects
    pointer_array(reader)  # Skill tags
    read_exact(reader, 4)  # Skill flags
    pointer_array(reader)  # Keywords
    read_exact(reader, 12)  # Description graph fields preceding its output references
    return pointers(payload, reader.tell())


def read_resources(data, wanted):
    with ((data / "globalgamemanagers.assets").open("rb") as file,
          mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as scripts):
        types = {}
        for path, offset, size in serialized_objects(scripts, 115):
            name = aligned_string(io.BytesIO(scripts[offset:offset + size]))
            if name in wanted:
                types[path] = name
    with ((data / "resources.assets").open("rb") as file,
          mmap.mmap(file.fileno(), 0, access=mmap.ACCESS_READ) as resources):
        script_file, _ = modifier_script_file(resources)
        for path, offset, size in serialized_objects(resources, 114):
            if size < 32:
                continue
            file_id, script = struct.unpack_from("<iq", resources, offset + 16)
            if file_id != script_file or script not in types:
                continue
            reader = io.BytesIO(resources[offset + 28:offset + size])
            label = aligned_string(reader)
            yield path, types[script], label, reader.read()


def number_label(value, format_id, int_format=False):
    if int_format:
        formats = (0, 4, 5, 5)
        if not 0 <= format_id < len(formats):
            raise UnresolvedTooltip("Unsupported integer display format")
        format_id = formats[format_id]
    if format_id == 0:
        return f"{value:.2f}".rstrip("0").rstrip(".")
    if format_id in (1, 2, 3):
        label = f"{abs(value) * 100:.2f}".rstrip("0").rstrip(".") + "%"
        prefix = "-" if format_id == 3 or value < 0 else "+" if format_id == 2 else ""
        return prefix + label
    if format_id in (4, 5, 6, 7):
        amount = f"{value:.2f}".rstrip("0").rstrip(".")
        return f"({amount}s)" if format_id == 4 else amount + {5: "s", 6: " min", 7: " h"}[format_id]
    raise UnresolvedTooltip("Unsupported numeric display format")


def formatted_value(value, format_id, int_format=False):
    if isinstance(value, RankValues):
        return {"skill": value.skill, "first": value.first_rank,
                "values": [number_label(item, format_id, int_format) for item in value.values]}
    return number_label(value, format_id, int_format)


def combine_text(*groups):
    output = []
    for parts in groups:
        for part in parts:
            if not part:
                continue
            if isinstance(part, str) and output and isinstance(output[-1], str):
                output[-1] += part
            else:
                output.append(part)
    return output


class TooltipGraph:
    def __init__(self, skill, payload, data, roots=None, inputs=None):
        self.skill = skill
        self.data = data
        self.nodes = managed_nodes(payload)
        self.roots = description_roots(payload, data.ids) if roots is None else roots
        self.inputs = inputs or {}
        self.unresolved = set()

    def localized(self, reader, fallback):
        key = table_reference(reader, self.data.ids)
        use_localized, = unpack(reader, "<I")
        return self.data.english.get(key, fallback) if use_localized else fallback

    def armor_table(self, fields):
        preset, first, count, armor, pieces_mode = struct.unpack_from("<5i", fields)
        if preset not in (0, 1) or armor not in (0, 1) or not 1 <= first <= first + count - 1 <= 7:
            raise UnresolvedTooltip("Unsupported armor tooltip table")
        pieces = self.data.numeric(pointer(fields, 20 if pieces_mode == 1 else 32), table=True)
        format_id = integer(fields, 72)
        if preset == 1:
            rank_mode = integer(fields, 44)
            ranks = self.data.numeric(pointer(fields, 48 if rank_mode == 1 else 60), table=True)
            ranks = ranks[1:self.skill["maxRank"] + 1]
        else:
            ranks = (1,)
        rows = [[number_label(value * multiplier, format_id) if value * multiplier else "—"
                 for value in pieces[first:first + count]] for multiplier in ranks]
        return [{"armor": "Flexible Armor" if armor == 0 else "Sturdy Armor",
                 "pieces": list(range(first, first + count)), "rows": rows, "skill": self.skill["id"]}]

    def input_string(self, payload):
        reader = io.BytesIO(payload)
        reader.seek(24)
        mode, = unpack(reader, "<I")
        fallback = aligned_string(reader)
        if mode == 2:
            read_exact(reader, 16)
            path, = unpack(reader, "<q")
            return self.text(path)
        if mode != 1:
            raise UnresolvedTooltip("Runtime string input")
        read_exact(reader, 24)
        return [RICH_TEXT.sub("", self.localized(reader, fallback))]

    def skill_spec(self, payload):
        mode = integer(payload, 24)
        if mode == 1:
            return self.data.skill_paths[pointer(payload, 28)]
        if mode == 0:
            kind, variable = self.nodes[ref(payload)]
            reader = io.BytesIO(variable)
            read_exact(reader, 4)
            if kind == "ScriptGraphSkillSpec" and aligned_string(reader) == "Skill":
                return self.skill
        raise UnresolvedTooltip("Runtime skill reference")

    def number_input(self, payload, number_type):
        mode = integer(payload, 24)
        if mode == 0:
            kind, variable = self.nodes[ref(payload)]
            reader = io.BytesIO(variable)
            read_exact(reader, 4)
            name = aligned_string(reader)
            if kind in ("ScriptGraphInt", "ScriptGraphFloat"):
                if name in self.inputs:
                    return self.inputs[name]
                if name == "SkillPoints":
                    return RankIndex(self.skill["id"])
            raise UnresolvedTooltip("Runtime numeric input")
        if mode == 2:
            return self.number(ref(payload, 48))
        if mode != 1:
            raise UnresolvedTooltip("Unsupported numeric input")
        if integer(payload, 44):
            return self.data.numeric(pointer(payload, 32), table=False)
        return struct.unpack_from("<f" if number_type == "Float" else "<i", payload, 28)[0]

    def lookup(self, path, index):
        values = self.data.numeric(path, table=True)
        if isinstance(index, RankIndex):
            return RankValues(index.skill, values)
        if isinstance(index, int):
            return values[min(max(index, 0), len(values) - 1)]
        raise UnresolvedTooltip("Runtime lookup index")

    def at_ranks(self, operation, *operands):
        sources = {value.skill for value in operands if isinstance(value, (RankIndex, RankValues))}
        if not sources:
            return operation(*operands)
        if len(sources) != 1:
            raise UnresolvedTooltip("Multiple rank sources for one tooltip value")
        skill, = sources

        def at_rank(value, rank):
            if isinstance(value, RankIndex):
                return rank
            if isinstance(value, RankValues):
                return value.values[min(max(rank - value.first_rank, 0), len(value.values) - 1)]
            return value

        return RankValues(skill, tuple(operation(*(at_rank(value, rank) for value in operands))
                                       for rank in range(self.data.nodes[skill]["maxRank"] + 1)))

    def number(self, path):
        kind, payload = self.nodes[path]
        if kind in ("ScriptGraphIntInput", "ScriptGraphFloatInput"):
            return self.number_input(payload, kind.removeprefix("ScriptGraph").removesuffix("Input"))
        fields = modifier_fields(payload).read()
        if kind == "GetPlayerSPModifier":
            return RankIndex(self.skill_spec(fields[52:])["id"])
        if kind in ("FloatIndexLookUpModifier", "IntIndexLookUpModifier") and integer(fields) == 1:
            return self.lookup(pointer(fields, 12), self.number_input(fields[24:], "Int"))
        if kind in ("SPEntityLookUpModifier", "IntSPEntityLookUpModifier"):
            skill = self.skill_spec(fields[52:])
            return self.lookup(pointer(fields, 116), RankIndex(skill["id"]))
        if kind == "FloatIncreaseValueModification":
            value = self.number_input(fields, "Float")
            count = self.number_input(fields[64:], "Int")
            increase = self.number_input(fields[120:], "Float")
            return value + count * increase
        if kind == "FloatToIntModifier":
            convert = (math.floor, round, math.ceil)[integer(fields, 64)]
            return convert(self.number_input(fields, "Float"))
        if kind == "IntToFloatModifier":
            return self.at_ranks(float, self.number_input(fields, "Int"))
        if kind == "SimpleFloatMultiplier":
            return self.at_ranks(operator.mul, self.number_input(fields, "Float"),
                                 self.number_input(fields[64:], "Float"))
        if kind == "IntVariableCompareModifier":
            operation = COMPARISONS[integer(fields, 112)]
            return self.at_ranks(operation, self.number_input(fields, "Int"),
                                 self.number_input(fields[56:], "Int"))
        if kind in ("SimpleConditionalIntModifier", "SimpleConditionalFloatModifier"):
            number_type = "Int" if kind == "SimpleConditionalIntModifier" else "Float"
            size = 56 if number_type == "Int" else 64
            if integer(fields, 24) != 2:
                raise UnresolvedTooltip("Unsupported tooltip condition")
            return self.at_ranks(lambda test, yes, no: yes if test else no, self.number(ref(fields, 48)),
                                 self.number_input(fields[56:56 + size], number_type),
                                 self.number_input(fields[56 + size:], number_type))
        if kind == "ConditionalIntModifier":
            entries = pointers(fields, 4)
            for entry in entries:
                entry_kind, payload = self.nodes[entry]
                rule = modifier_fields(payload).read()
                if entry_kind != "ConditionalIntModifierEntry" or integer(rule, 24) != 2:
                    raise UnresolvedTooltip("Unsupported tooltip condition")
                if self.number(ref(rule, 48)):
                    return self.number_input(rule[56:], "Int")
            return self.number_input(fields[8 + 8 * len(entries):], "Int")
        if kind == "GetSkillObjectFloatPropertyModifier" and integer(fields, 64) == 0:
            return self.data.object_value(pointer(fields, 52), "lifetime")
        if kind == "GetSkillObjectIntPropertyModifier" and integer(fields, 12) == 6:
            return self.data.object_value(pointer(fields), "ammunition")
        if kind in ("FloatOperationModifier", "IntOperationModifier"):
            number_type = "Float" if kind.startswith("Float") else "Int"
            args = pointers(fields, 4)
            offset = 8 + 8 * len(args)
            operation, variadic = struct.unpack_from("<II", fields, offset)
            if variadic:
                operands = [self.number(arg) for arg in args]
            else:
                size = 56 if number_type == "Int" else 64
                operands = [self.number_input(fields[start:], number_type) for start in (offset + 8, offset + 8 + size)]
            if operation == 6:
                combine = math.pow if number_type == "Float" else operator.mod
            else:
                combine = OPERATIONS[operation]
            result = operands[0]
            for value in operands[1:]:
                result = self.at_ranks(combine, result, value)
                if number_type == "Int" and operation == 3:
                    result = self.at_ranks(int, result)
            return result
        raise UnresolvedTooltip(kind)

    def string_lookup(self, fields):
        path, format_id, mode = pointer(fields), integer(fields, 12), integer(fields, 16)
        if mode == 1:
            value = self.lookup(path, self.number_input(fields[20:], "Int"))
            return [formatted_value(value, format_id)]
        if mode != 0:
            raise UnresolvedTooltip("Unsupported rank display mode")
        offset = self.number_input(fields[76:], "Int")
        count = self.number_input(fields[132:], "Int")
        if not isinstance(offset, int) or not isinstance(count, int):
            raise UnresolvedTooltip("Runtime rank display range")
        values = self.data.numeric(path, table=True)[1 + offset:]
        values = values[:count or self.skill["maxRank"]]
        if not values:
            raise UnresolvedTooltip("Empty tooltip rank series")
        series = formatted_value(RankValues(self.skill["id"], values, 1), format_id)
        return [{**series, "series": True}]

    def number_string(self, fields, number_type):
        mode, format_id = struct.unpack_from("<2I", fields)
        if mode == 1:
            start = 72 if number_type == "Float" else 64
            value = self.lookup(pointer(fields, start), self.number_input(fields[start + 12:], "Int"))
        elif mode == 0:
            value = self.number_input(fields[8:], number_type)
        else:
            raise UnresolvedTooltip("Unsupported value formatting mode")
        if isinstance(value, RankIndex):
            value = RankValues(value.skill, tuple(range(self.data.nodes[value.skill]["maxRank"] + 1)))
        return [formatted_value(value, format_id, number_type == "Int")]

    def format_text(self, reader):
        template = self.localized(reader, aligned_string(reader))
        array_mode, = unpack(reader, "<I")
        if array_mode not in (0, 1):
            raise UnresolvedTooltip("Runtime format argument array")
        args = pointers(reader.getbuffer(), reader.tell())
        template = RICH_TEXT.sub("", template).strip()
        groups = []
        cursor = 0
        for token in TOKEN.finditer(template):
            groups.append([template[cursor:token.start()]])
            groups.append(self.text(args[int(token[1])]))
            cursor = token.end()
        groups.append([template[cursor:]])
        return combine_text(*groups)

    def recover_text(self, path):
        try:
            return self.text(path)
        except (KeyError, IndexError, ValueError, TypeError, ArithmeticError, RecursionError, struct.error) as error:
            name = self.nodes.get(path, ("Tooltip reference",))[0]
            self.unresolved.add(str(error) if isinstance(error, UnresolvedTooltip) else name)
            return []

    @lru_cache(maxsize=2048)
    def text(self, path):
        kind, payload = self.nodes[path]
        if kind == "ScriptGraphStringInput":
            return self.input_string(payload)
        reader = modifier_fields(payload)
        if kind == "StringFormatModifier":
            return self.format_text(reader)
        fields = reader.read()
        if kind == "AddTextModifier":
            return self.input_string(fields[100:])
        if kind == "AddTableModifier":
            return self.armor_table(fields)
        if kind == "SkillKeywordStringModifier":
            if integer(fields, 24) != 1:
                raise UnresolvedTooltip("Runtime keyword")
            keyword = self.data.keywords[pointer(fields, 28)]
            return [{"keyword": keyword}]
        if kind == "StringSkillModifier":
            skill = self.skill_spec(fields)
            return [skill.get("parent", skill["name"])]
        if kind in ("StringFloatLookUpValueModifier", "StringIntLookUpValueModifier"):
            return self.string_lookup(fields)
        if kind in ("IntToStringModifier", "FloatToStringModifier"):
            return self.number_string(fields, "Int" if kind.startswith("Int") else "Float")
        if kind == "BulletPointListModifier":
            groups = [["• ", *line] for arg in pointers(fields, 4) if (line := self.recover_text(arg))]
            for group in groups[1:]:
                group[0] = "\n• "
            return combine_text(*groups)
        if kind == "AddOrderedListModifier":
            entries = [self.recover_text(arg) for arg in pointers(fields, 124)]
            return [{"options": entries, "skill": self.skill["id"]}]
        if kind == "AddSubSkillModifier":
            skill = self.skill_spec(fields[116:])
            return [{"include": skill["id"]}]
        raise UnresolvedTooltip(kind)


class TooltipData:
    def __init__(self, data, catalog):
        self.ids, self.english = english_skills(data)
        resources = skill_resources(data)
        self.nodes = {}
        for category in catalog["categories"]:
            for tree in category["trees"]:
                for node in [*tree["passives"], *tree["actives"], tree["ultimate"]]:
                    self.nodes[node["id"]] = node
                    for child in [*node.get("enhancers", []), *node.get("specializations", [])]:
                        self.nodes[child["id"]] = {**child, "parent": node["name"]}

        self.payloads, self.skill_paths = {}, {}
        for path, (label, payload) in resources["SkillSpec"].items():
            node_id = label.removesuffix(".Skill")
            if node_id in self.nodes:
                self.skill_paths[path] = self.nodes[node_id]
                self.payloads[node_id] = payload
        self.keywords = {}
        bundles = data / "StreamingAssets/aa/StandaloneWindows64"
        keyword_names = dict(self.english)
        for table in ("effect", "faction"):
            keys = read_table(bundles / "localization-assets-shared_assets_all.bundle", table)
            english = read_table(bundles / "localization-string-tables-english(en)_assets_all.bundle", table, "en")
            keyword_names.update({key: english[entry] for entry, key in keys.items() if entry in english})
        for path, (label, payload) in resources["SkillKeywordSpec"].items():
            key = localized_reference(io.BytesIO(payload), self.ids, allow_other_table=True)
            self.keywords[path] = keyword_names.get(key) or key or label
        self.values = {path: (kind, payload) for path, kind, _, payload in read_resources(data, VALUE_TYPES)}

    def object_value(self, path, value):
        kind, payload = self.values[path]
        reader = io.BytesIO(payload)
        aligned_string(reader)
        localized_reference(reader, self.ids, allow_other_table=True)
        fields = reader.read()
        if value == "lifetime" and integer(fields, 8) == 0:
            return struct.unpack_from("<f", fields, 12)[0]
        if value == "ammunition" and kind == "Turret":
            header = MANAGED_NODE.search(fields)
            if header:
                # The registry starts with its version, count and a null entry.
                end = header.start() - 8 - 28
                if integer(fields, end) == 2 and ref(fields, end + 8) == -2:
                    return integer(fields, end - 44)
        raise UnresolvedTooltip(f"Unsupported skill object {value}")

    @lru_cache(maxsize=None)
    def numeric(self, path, table):
        kind, payload = self.values[path]
        if table and kind in ("FloatIntLookUpVariable", "IntLookUpVariable"):
            number_type = "Float" if kind.startswith("Float") else "Int"
            try:
                return tuple(lookup_table(payload, number_type))
            except ValueError:
                root = ref(payload, 56)
                graph = TooltipGraph(None, payload, self, roots=(root,))
                node_kind, root_node = graph.nodes[root]
                if node_kind == f"{number_type}IndexLookUpModifier":
                    fields = modifier_fields(root_node).read()
                    if integer(fields) == 0 and integer(fields, 4) == 1:
                        return tuple(graph.number(arg) for arg in pointers(fields, 8))
                values = []
                for index in range(11):
                    graph.inputs["Index"] = index
                    values.append(graph.number(root))
                return tuple(values)
        if not table and kind in ("ScriptGraphFloatObject", "ScriptGraphIntObject"):
            return struct.unpack_from("<f" if kind == "ScriptGraphFloatObject" else "<i", payload)[0]
        raise UnresolvedTooltip(f"Unsupported tooltip value source {kind}")


def installed_skill_tooltips(package, catalog):
    lookup = TooltipData(package / "PersistOnlineClient_Data", catalog)
    output, unresolved = {}, {}
    for node_id, node in lookup.nodes.items():
        graph = TooltipGraph(node, lookup.payloads[node_id], lookup)
        lines = [text for path in graph.roots if (text := graph.recover_text(path))]
        if graph.unresolved:
            unresolved[node_id] = sorted(graph.unresolved)
        output[node_id] = {"lines": lines, "partial": bool(graph.unresolved)}
    return {"clientVersion": catalog["clientVersion"], "skills": output}, unresolved
