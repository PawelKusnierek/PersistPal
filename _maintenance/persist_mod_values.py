"""Evaluate the modifier value graphs used by the installed client."""

import io
import math
import struct
from functools import lru_cache

from persist_localization import aligned_string, read_exact, unpack


MAX_PROGRESS_INDEX = 1  # Mod.GetTierMaxValue passes this index to its tier lookup.
ROOT_REGISTRY_OFFSET = 84
FLOAT_ARGUMENT_SIZE = 64
NODE_SIZES = {
    "ScriptGraphBlackboard": 64,
    "ScriptGraphInt": 20,
    "SimpleFloatMultiplier": 144,
    "IntToFloatModifier": 72,
    "FloatIndexLookUpModifier": 96,
}


def graph_nodes(graph):
    """Read the version-2 managed references in a FloatIntLookUpVariable."""
    reader = io.BytesIO(graph)
    reader.seek(ROOT_REGISTRY_OFFSET)
    version, count = unpack(reader, "<II")
    if version != 2 or not 1 <= count <= len(graph) // 20:
        raise ValueError("Unsupported modifier graph reference registry")
    nodes = {}
    for _ in range(count):
        ref_id, = unpack(reader, "<q")
        kind, namespace, assembly = (aligned_string(reader) for _ in range(3))
        if ref_id in (-1, -2) and (kind, namespace, assembly) == ("", "", ""):
            continue
        if namespace != "ScriptGraph" or assembly != "ScriptGraph" or kind not in NODE_SIZES:
            raise ValueError(f"Unsupported modifier graph node {kind!r}")
        if ref_id in nodes:
            raise ValueError("Duplicate modifier graph reference")
        nodes[ref_id] = (kind, read_exact(reader, NODE_SIZES[kind]))
    if reader.read(1):
        raise ValueError("Unexpected trailing fields in a modifier graph")
    return nodes


def single(value):
    return struct.unpack("<f", struct.pack("<f", value))[0]


def maximum_values(records, graphs):
    @lru_cache(maxsize=None)
    def evaluate(path_id):
        graph = graphs[path_id]
        nodes = graph_nodes(graph)

        def index(ref_id):
            kind, argument = nodes[ref_id]
            reader = io.BytesIO(argument)
            mode, = unpack(reader, "<I")
            if kind != "ScriptGraphInt" or mode != 0 or aligned_string(reader) != "Index":
                raise ValueError("Unrecognized modifier graph index input")
            return MAX_PROGRESS_INDEX

        def value(argument):
            if len(argument) != FLOAT_ARGUMENT_SIZE:
                raise ValueError("Incomplete modifier graph float argument")
            mode, constant = struct.unpack_from("<If", argument, 32)
            if mode == 1:
                return constant
            if mode != 2:
                raise ValueError(f"Unsupported modifier graph float mode {mode}")

            ref_id, = struct.unpack_from("<q", argument, 56)
            kind, payload = nodes[ref_id]
            if kind == "SimpleFloatMultiplier":
                return single(value(payload[8:72]) * value(payload[72:136]))
            if kind == "IntToFloatModifier":
                return float(index(struct.unpack_from("<q", payload, 16)[0]))
            if kind == "FloatIndexLookUpModifier" and payload[16] == 1:
                file_id, target, arg = struct.unpack_from("<iqq", payload, 28)
                if file_id != 0:
                    raise ValueError("Modifier value points to an external graph")
                index(arg)
                return evaluate(target)
            raise ValueError(f"Unsupported modifier value expression {kind}")

        result = value(graph[:FLOAT_ARGUMENT_SIZE])
        if not math.isfinite(result) or result < 0:
            raise ValueError("Modifier graph did not produce a nonnegative finite value")
        return result

    values = {}
    unresolved = {}
    for key, record in records.items():
        try:
            cap = max(evaluate(path_id) for path_id in record.tier_graphs)
            if record.value_format == 0:
                values[key] = f"{cap:.0f}"
            elif record.value_format == 1:
                percent = f"{cap * 100:.1f}".removesuffix(".0")
                values[key] = f"{percent}%"
            else:
                raise ValueError(f"Unsupported modifier display format {record.value_format}")
        except KeyError:
            unresolved[key] = "A value graph or managed reference is missing"
        except RecursionError:
            unresolved[key] = "A value graph has cyclic or excessive nesting"
        except (ValueError, struct.error, OverflowError) as error:
            unresolved[key] = str(error)
    return values, unresolved
