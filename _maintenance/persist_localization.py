"""Read the installed client's Unity Addressables localization tables in memory."""

import io
import mmap
import struct


def read_exact(stream, size):
    value = stream.read(size)
    if len(value) != size:
        raise ValueError("Truncated Unity data")
    return value


def unpack(stream, fmt):
    return struct.unpack(fmt, read_exact(stream, struct.calcsize(fmt)))


def c_string(stream):
    value = bytearray()
    while (byte := read_exact(stream, 1)) != b"\0":
        value.extend(byte)
    return value.decode("utf-8")


def align(stream, boundary):
    stream.seek(-stream.tell() % boundary, io.SEEK_CUR)


def aligned_string(stream):
    size, = unpack(stream, "<I")
    value = read_exact(stream, size).decode("utf-8")
    align(stream, 4)
    return value


def lz4_length(source, position, length):
    if length == 15:
        while True:
            extra = source[position]
            position += 1
            length += extra
            if extra != 255:
                break
    return length, position


def decompress(source, size, compression):
    # UnityFS uses the same raw LZ4 block format for LZ4 and LZ4HC.
    if compression == 0 and len(source) == size:
        return source
    if compression not in (2, 3):
        raise ValueError(f"Unsupported UnityFS compression or size ({compression})")

    result = bytearray()
    position = 0
    while position < len(source):
        token = source[position]
        literal_count, position = lz4_length(source, position + 1, token >> 4)
        result.extend(source[position:position + literal_count])
        position += literal_count
        if position == len(source):
            break
        distance, = struct.unpack_from("<H", source, position)
        count, position = lz4_length(source, position + 2, token & 15)
        count += 4
        if not 0 < distance <= len(result) or len(result) + count > size:
            raise ValueError("Invalid LZ4 match in a UnityFS block")
        pattern = result[-distance:]
        result.extend((pattern * ((count + distance - 1) // distance))[:count])
    if len(result) != size:
        raise ValueError("Unexpected decompressed UnityFS block size")
    return result


def serialized_files(path):
    with path.open("rb") as bundle:
        signature = c_string(bundle)
        version, = unpack(bundle, ">I")
        if signature != "UnityFS" or version not in (7, 8):
            raise ValueError("Unsupported UnityFS header")
        c_string(bundle)  # Player version
        c_string(bundle)  # Engine version
        size, compressed_size, directory_size, flags = unpack(bundle, ">QIII")
        align(bundle, 16)
        blocks_start = bundle.tell()
        if flags & 0x80:  # Directory stored at end of bundle
            bundle.seek(size - compressed_size)
        directory = io.BytesIO(decompress(read_exact(bundle, compressed_size), directory_size, flags & 63))
        if flags & 0x80:
            bundle.seek(blocks_start)
        if flags & 0x200:  # Block data padded to a 16-byte boundary
            align(bundle, 16)

        read_exact(directory, 16)  # Uncompressed data hash
        block_count, = unpack(directory, ">I")
        blocks = [unpack(directory, ">IIH") for _ in range(block_count)]
        file_count, = unpack(directory, ">I")
        files = []
        for _ in range(file_count):
            start, length, file_flags = unpack(directory, ">QQI")
            c_string(directory)  # Internal file path
            if file_flags & 4:
                files.append((start, length))

        content = bytearray()
        for length, compressed, block_flags in blocks:
            content.extend(decompress(read_exact(bundle, compressed), length, block_flags & 63))
        for start, length in files:
            if start + length > len(content):
                raise ValueError("UnityFS file extends beyond the bundle data")
            yield content[start:start + length]


def serialized_object_table(content):
    stream = content if isinstance(content, mmap.mmap) else io.BytesIO(content)
    stream.seek(0)
    _, _, version, _, endian = unpack(stream, ">IIIIB3x")
    if version != 22 or endian != 0:
        raise ValueError("Unsupported Unity serialized file format")
    _, file_size, data_offset, _ = unpack(stream, ">IQQQ")
    if file_size != len(content):
        raise ValueError("Unexpected Unity serialized file size")
    c_string(stream)  # Unity version
    _, has_type_tree, type_count = unpack(stream, "<IBI")
    classes = []
    for _ in range(type_count):
        class_id, _, _ = unpack(stream, "<iBh")
        classes.append(class_id)
        read_exact(stream, 32 if class_id == 114 else 16)  # Script ID and type hash
        if has_type_tree:
            nodes, strings = unpack(stream, "<II")
            stream.seek(32 * nodes + strings, io.SEEK_CUR)
            dependencies, = unpack(stream, "<I")
            stream.seek(4 * dependencies, io.SEEK_CUR)

    count, = unpack(stream, "<I")
    align(stream, 4)
    start = stream.tell()
    if start + 24 * count > data_offset:
        raise ValueError("Unity object table extends into object data")
    return stream, classes, data_offset, start, count


def serialized_objects(content, class_id):
    _, classes, data_offset, start, count = serialized_object_table(content)
    for index in range(count):
        path_id, offset, size, type_index = struct.unpack_from("<qQII", content, start + 24 * index)
        if classes[type_index] != class_id:
            continue
        offset += data_offset
        if offset + size > len(content):
            raise ValueError("Unity object extends beyond the serialized file")
        yield path_id, offset, size


def mono_behaviours(content):
    """Find named MonoBehaviour objects in a Unity serialized file."""
    for _, offset, size in serialized_objects(content, class_id=114):
        if size < 32:
            continue
        obj = io.BytesIO(content[offset:offset + size])
        obj.seek(28)  # Game object pointer, enabled flag and script pointer
        yield aligned_string(obj), obj


def read_table(bundle, collection, locale=None):
    name = f"{collection}_{locale}" if locale else f"{collection} Shared Data"
    objects = (obj for content in serialized_files(bundle)
               for object_name, obj in mono_behaviours(content) if object_name == name)
    obj = next(objects, None)
    if obj is None or next(objects, None) is not None:
        raise ValueError(f"Expected exactly one {name} localization object")

    if aligned_string(obj) != (locale or collection):
        raise ValueError(f"Unexpected localization identifier for {name}")
    if locale:
        read_exact(obj, 12)  # Shared data pointer
        skip_metadata(obj)
    else:
        guid = aligned_string(obj)
        if len(guid) != 32:
            raise ValueError(f"Unexpected collection GUID for {name}")

    count, = unpack(obj, "<I")
    entries = {}
    for _ in range(count):
        key, = unpack(obj, "<q")
        text = aligned_string(obj)
        skip_metadata(obj)
        if key <= 0 or key in entries:
            raise ValueError(f"Invalid or duplicate localization entry ID in {name}")
        entries[key] = text
    if not entries:
        raise ValueError(f"Empty localization table {name}")
    return entries


def skip_metadata(stream):
    count, = unpack(stream, "<I")
    read_exact(stream, 8 * count)  # Managed-reference IDs
