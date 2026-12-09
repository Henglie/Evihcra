"""CLI argument boundaries and malformed OPC streams, checked against Python/zlib."""
import argparse
import binascii
import gzip
import hashlib
import io
import json
import math
from pathlib import Path
import struct
import subprocess
import tarfile
import tempfile
import zipfile
import zlib


def empty_dynamic(eob_width=1, distance_width=0, incomplete_meta=False):
    """Build an empty dynamic DEFLATE block with independently chosen tree lengths."""
    bits = []

    def put(value, width):
        bits.extend((value >> bit) & 1 for bit in range(width))

    lengths = [0] * 256 + [eob_width, distance_width]
    alphabet = sorted(set(lengths))
    meta = [0] * 19
    for i, symbol in enumerate(alphabet):
        meta[symbol] = (1 if len(alphabet) == 2 or i == 0 else 2) + int(incomplete_meta)
    order = (16, 17, 18, 0, 8, 7, 9, 6, 10, 5, 11, 4, 12, 3, 13, 2, 14, 1, 15)
    count = max(4, max(order.index(symbol) + 1 for symbol in alphabet))
    put(1, 1)  # final
    put(2, 2)  # dynamic
    put(0, 5)  # 257 literal/length codes
    put(0, 5)  # one distance code
    put(count - 4, 4)
    for symbol in order[:count]:
        put(meta[symbol], 3)
    code, previous, codes = 0, 0, {}
    for symbol in sorted(alphabet, key=lambda s: (meta[s], s)):
        code <<= meta[symbol] - previous
        codes[symbol] = code
        previous = meta[symbol]
        code += 1
    for length in lengths:
        bits.extend((codes[length] >> bit) & 1 for bit in reversed(range(meta[length])))
    put(0, eob_width)  # sole literal/length symbol: end of block
    result = bytearray((len(bits) + 7) // 8)
    for bit, value in enumerate(bits):
        result[bit // 8] |= value << (bit % 8)
    return bytes(result)


def document(path, raw, directory=False, crc=0):
    """Wrap the chosen raw stream in an otherwise ordinary, readable OPC ZIP."""
    entries = [("[Content_Types].xml", b"<Types/>", 0, None),
               ("_rels/.rels", b"<Relationships/>", 0, None)]
    if directory:
        entries.append(("word/", raw, 8, crc))
        entries.append(("word/document.xml", b"<document/>", 0, None))
    else:
        entries.append(("word/document.xml", raw, 8, crc))
    output, central = bytearray(), bytearray()
    for name, packed, method, override in entries:
        name = name.encode()
        checksum = binascii.crc32(packed) if override is None else override
        size = len(packed) if method == 0 else 0
        offset = len(output)
        output += struct.pack("<I5H3I2H", 0x04034B50, 20, 0x800, method, 0, 33,
                              checksum, len(packed), size, len(name), 0) + name + packed
        central += struct.pack("<I6H3I5H2I", 0x02014B50, 20, 20, 0x800, method, 0, 33,
                               checksum, len(packed), size, len(name), 0, 0, 0, 0, 0, offset) + name
    offset = len(output)
    output += central
    output += struct.pack("<I4H2IH", 0x06054B50, 0, 0, len(entries), len(entries),
                          len(central), offset, 0)
    path.write_bytes(output)


# --- Input compatibility fixtures (ZIP/OPC) -------------------------------
# These construct raw DEFLATE streams and ZIP structures independently of the
# Evihcra encoder, so that read_document() / ZipSource() input paths are
# exercised against fixtures built only from the ZIP/DEFLATE specifications.

def _put_bits(bits, value, width):
    bits.extend((value >> bit) & 1 for bit in range(width))


def deflate_stored_block(data, final=True):
    """RFC 1951 BTYPE=0: an uncompressed (stored) DEFLATE block."""
    bits = []
    _put_bits(bits, 1 if final else 0, 1)
    _put_bits(bits, 0, 2)  # BTYPE=00
    while len(bits) % 8:
        bits.append(0)
    for byte in struct.pack("<HH", len(data), len(data) ^ 0xFFFF) + data:
        for bit in range(8):
            bits.append((byte >> bit) & 1)
    result = bytearray((len(bits) + 7) // 8)
    for bit, value in enumerate(bits):
        result[bit // 8] |= value << (bit % 8)
    return bytes(result)


def _fixed_lit_dist():
    """RFC 1951 §3.2.6 fixed literal/length alphabet -> {sym: (code, width)}."""
    codes = {}
    code = 0x30
    for sym in range(0, 144):
        codes[sym] = (code, 8); code += 1
    code = 0x190
    for sym in range(144, 256):
        codes[sym] = (code, 9); code += 1
    code = 0x00
    for sym in range(256, 280):
        codes[sym] = (code, 7); code += 1
    code = 0xC0
    for sym in range(280, 288):
        codes[sym] = (code, 8); code += 1
    return codes


_FIXED_LIT = _fixed_lit_dist()
_FIXED_DIST = {d: (d, 5) for d in range(32)}
_LEN_BASE = [3, 4, 5, 6, 7, 8, 9, 10, 11, 13, 15, 17, 19, 23, 27, 31, 35, 43,
             51, 59, 67, 83, 99, 115, 131, 163, 195, 227, 258]
_LEN_EXTRA = [0, 0, 0, 0, 0, 0, 0, 0, 1, 1, 1, 1, 2, 2, 2, 2, 3, 3, 3, 3,
              4, 4, 4, 4, 5, 5, 5, 5, 0]
_DIST_BASE = [1, 2, 3, 4, 5, 7, 9, 13, 17, 25, 33, 49, 65, 97, 129, 193, 257,
              385, 513, 769, 1025, 1537, 2049, 3073, 4097, 6145, 8193, 12289,
              16385, 24577]


def _emit(bits, sym, table):
    """RFC 1951 §3.1.1: Huffman codes are packed MSB-first."""
    code, width = table[sym]
    for bit in range(width - 1, -1, -1):
        bits.append((code >> bit) & 1)


def deflate_fixed_block(data, final=True):
    """RFC 1951 BTYPE=1: a fixed-Huffman block, with length/distance matches."""
    bits = []
    _put_bits(bits, 1 if final else 0, 1)
    _put_bits(bits, 1, 2)  # BTYPE=01
    i = 0
    while i < len(data):
        best_len, best_dist = 0, 0
        for dist in range(1, min(i, 32768) + 1):
            if data[i - dist] != data[i]:
                continue
            length = 0
            while (i + length < len(data) and length < 258 and
                   data[i - dist + length] == data[i + length]):
                length += 1
            if length >= 3 and length > best_len:
                best_len, best_dist = length, dist
        if best_len >= 3:
            sym = 257
            while sym < 285 and (_LEN_BASE[sym - 257] + (1 << _LEN_EXTRA[sym - 257]) - 1) < best_len:
                sym += 1
            _emit(bits, sym, _FIXED_LIT)
            _put_bits(bits, best_len - _LEN_BASE[sym - 257], _LEN_EXTRA[sym - 257])
            dsym = 29
            while dsym > 0 and _DIST_BASE[dsym] > best_dist:
                dsym -= 1
            _emit(bits, dsym, _FIXED_DIST)
            _put_bits(bits, best_dist - _DIST_BASE[dsym],
                      dsym // 2 - 1 if dsym >= 4 else 0)
            i += best_len
        else:
            _emit(bits, data[i], _FIXED_LIT)
            i += 1
    _emit(bits, 256, _FIXED_LIT)
    result = bytearray((len(bits) + 7) // 8)
    for bit, value in enumerate(bits):
        result[bit // 8] |= value << (bit % 8)
    return bytes(result)


def deflate_btype(raw):
    """Return (BFINAL, BTYPE) of the first DEFLATE block."""
    return raw[0] & 1, (raw[0] >> 1) & 3


def opc_input(path, main_data, main_stream, *, method=8, bit3=False,
              zip64_unpacked=False, zip64_compressed=False, zip64_offset=False,
              central_crc=None, extra_parts=()):
    """Build an OPC ZIP whose word/document.xml uses the given raw stream.

    Central-directory CRC/sizes reflect the uncompressed data (per APPNOTE),
    so the fixture is independently valid. bit3 writes a data descriptor;
    zip64_unpacked/zip64_compressed/zip64_offset set 0xFFFFFFFF placeholders in
    the central directory with the real 64-bit values in a ZIP64 extra field,
    in APPNOTE order: uncompressed size, compressed size, local-header offset.
    """
    parts = [("[Content_Types].xml", b"<Types/>"), ("_rels/.rels", b"<Relationships/>")]
    parts += list(extra_parts)
    parts.append(("word/document.xml", main_data))
    output, stored = bytearray(), []
    for name, data in parts[:-1]:
        nb = name.encode()
        offset = len(output)
        stored.append((name, data, offset))
        crc = binascii.crc32(data) & 0xFFFFFFFF
        output += struct.pack("<I5H3I2H", 0x04034B50, 20, 0x800, 0, 0, 33,
                              crc, len(data), len(data), len(nb), 0) + nb + data
    nb = parts[-1][0].encode()
    main_offset = len(output)
    main_crc = binascii.crc32(main_data) & 0xFFFFFFFF
    real_crc = main_crc if central_crc is None else central_crc
    flags = 0x800 | (0x08 if bit3 else 0)
    # ZIP64 extended records require version needed to extract >= 4.5 (45).
    zip64 = zip64_unpacked or zip64_compressed or zip64_offset
    version = 45 if zip64 else 20
    if bit3:
        output += struct.pack("<I5H3I2H", 0x04034B50, version, flags, method, 0, 33,
                              0, 0, 0, len(nb), 0) + nb + main_stream
        output += struct.pack("<IIII", 0x08074B50, main_crc,
                              len(main_stream), len(main_data))
    else:
        output += struct.pack("<I5H3I2H", 0x04034B50, version, flags, method, 0, 33,
                              main_crc, len(main_stream), len(main_data),
                              len(nb), 0) + nb + main_stream
    central = bytearray()
    for name, data, offset in stored:
        nb2 = name.encode()
        crc = binascii.crc32(data) & 0xFFFFFFFF
        central += struct.pack("<I6H3I5H2I", 0x02014B50, 20, 20, 0x800, 0, 0, 33,
                               crc, len(data), len(data), len(nb2), 0, 0, 0, 0, 0,
                               offset) + nb2
    c_size = 0xFFFFFFFF if zip64_compressed else len(main_stream)
    u_size = 0xFFFFFFFF if zip64_unpacked else len(main_data)
    c_offset = 0xFFFFFFFF if zip64_offset else main_offset
    extra = b""
    if zip64:
        # APPNOTE 4.5.3: only placeholder fields appear, in fixed order
        # (uncompressed size, compressed size, relative header offset).
        values = b""
        if zip64_unpacked:
            values += struct.pack("<Q", len(main_data))
        if zip64_compressed:
            values += struct.pack("<Q", len(main_stream))
        if zip64_offset:
            values += struct.pack("<Q", main_offset)
        extra = struct.pack("<HH", 0x0001, len(values)) + values
    central += struct.pack("<I6H3I5H2I", 0x02014B50, 20, version, flags, method, 0, 33,
                           real_crc, c_size, u_size, len(nb), len(extra),
                           0, 0, 0, 0, c_offset) + nb + extra
    central_start = len(output)
    output += central
    output += struct.pack("<I4H2IH", 0x06054B50, 0, 0, len(parts), len(parts),
                          len(central), central_start, 0)
    path.write_bytes(output)
    return path


def zip64_many_members(path, count):
    """Build a ZIP container with count entries using a real ZIP64 EOCD.

    The part names are OPC-style but [Content_Types].xml and _rels/.rels are
    placeholder XML, so this exercises ZIP64 EOCD/locator reading; it is not a
    validated OPC/Office document.
    """
    parts = [("[Content_Types].xml", b"<Types/>"), ("_rels/.rels", b"<Relationships/>")]
    parts += [(f"word/media/part{i}.bin", b"x" * 8) for i in range(count - 3)]
    parts.append(("word/document.xml", b"<w:document/>"))
    output, stored = bytearray(), []
    for name, data in parts:
        nb = name.encode()
        offset = len(output)
        stored.append((name, data, offset))
        crc = binascii.crc32(data) & 0xFFFFFFFF
        output += struct.pack("<I5H3I2H", 0x04034B50, 45, 0x800, 0, 0, 33,
                              crc, len(data), len(data), len(nb), 0) + nb + data
    central = bytearray()
    for name, data, offset in stored:
        nb = name.encode()
        crc = binascii.crc32(data) & 0xFFFFFFFF
        central += struct.pack("<I6H3I5H2I", 0x02014B50, 20, 45, 0x800, 0, 0, 33,
                               crc, len(data), len(data), len(nb), 0, 0, 0, 0, 0,
                               offset) + nb
    central_start = len(output)
    output += central
    z64 = struct.pack("<IQHHIIQQQQ", 0x06064B50, 44, 45, 45, 0, 0,
                      count, count, len(central), central_start)
    locator = struct.pack("<IIQI", 0x07064B50, 0, central_start + len(central), 1)
    eocd = struct.pack("<I4H2IH", 0x06054B50, 0, 0, 0xFFFF, 0xFFFF,
                       0xFFFFFFFF, 0xFFFFFFFF, 0)
    output += z64 + locator + eocd
    path.write_bytes(output)
    return path


def zip_central_order_input(path, doc_data, central_order):
    """Build an OPC ZIP whose Central Directory order differs from the physical
    Local File Header order (APPNOTE 6.3.9 §4.4.1.3 permits this).

    The local records are written in a fixed physical order and are never moved;
    only the central directory records are emitted in `central_order`. The XML
    parts are lightweight placeholders, so this is not a validated OPC document.
    """
    local_order = ["[Content_Types].xml", "_rels/.rels", "word/document.xml"]
    assert sorted(central_order) == sorted(local_order), "Central order is not a permutation of the local order"
    compressor = zlib.compressobj(level=6, wbits=-15)
    stream = compressor.compress(doc_data) + compressor.flush()
    assert stream, "DEFLATE stream is empty"
    payloads = {"[Content_Types].xml": b"<Types/>",
                "_rels/.rels": b"<Relationships/>",
                "word/document.xml": doc_data}
    output, central = bytearray(), {}
    for name in local_order:
        data = payloads[name]
        method = 8 if name == "word/document.xml" else 0
        packed = stream if method == 8 else data
        offset = len(output)
        checksum = binascii.crc32(data) & 0xFFFFFFFF
        nb = name.encode()
        output += struct.pack("<I5H3I2H", 0x04034B50, 20, 0x800, method, 0, 33,
                              checksum, len(packed), len(data), len(nb), 0) + nb + packed
        central[name] = struct.pack("<I6H3I5H2I", 0x02014B50, 20, 20, 0x800, method, 0, 33,
                                    checksum, len(packed), len(data), len(nb), 0, 0, 0, 0, 0,
                                    offset) + nb
    central_start = len(output)
    for name in central_order:
        output += central[name]
    central_size = len(output) - central_start
    output += struct.pack("<I4H2IH", 0x06054B50, 0, 0, len(local_order), len(local_order),
                          central_size, central_start, 0)
    path.write_bytes(output)
    return stream


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--exe", type=Path, required=True)
    parser.add_argument("--report", type=Path)
    args = parser.parse_args()
    exe = args.exe.resolve()
    cases = []
    with tempfile.TemporaryDirectory(prefix="evihcra-regressions-") as temporary:
        root = Path(temporary).resolve()

        def cli(*arguments, timeout=30):
            return subprocess.run([str(exe), *map(str, arguments)], cwd=root,
                                  capture_output=True, timeout=timeout)

        def record(name, action):
            try:
                action()
                cases.append({"case": name, "status": "PASS"})
            except AssertionError as error:
                cases.append({"case": name, "status": "FAIL", "detail": str(error)})

        (root / "--lang").write_bytes(b"option-looking filename")
        (root / "payload.bin").write_bytes(b"payload")

        def positional_language():
            result = cli("create", "-o", "positional.zip", "--json", "--", "--lang", "payload.bin")
            assert result.returncode == 0, result.stderr.decode()
            with zipfile.ZipFile(root / "positional.zip") as archive:
                assert archive.read("--lang") == b"option-looking filename"
                assert archive.read("payload.bin") == b"payload"
        record("option-like filenames after --", positional_language)

        def output_language():
            result = cli("create", "-o", "--lang", "--format", "zip", "payload.bin", "--json")
            # The existing file must be protected; its name is an output value, not an option.
            assert result.returncode != 0 and json.loads(result.stderr)["error"] == "output_exists", result.stderr.decode()
            assert (root / "--lang").read_bytes() == b"option-looking filename"
        record("option-like output value keeps no-overwrite behavior", output_language)

        def positional_json():
            (root / "--json").write_bytes(b"literal json name")
            result = cli("create", "--lang", "en", "-o", "literal.zip", "--", "--json")
            assert result.returncode == 0 and not result.stdout.startswith(b"{"), result.stdout.decode()
            with zipfile.ZipFile(root / "literal.zip") as archive:
                assert archive.read("--json") == b"literal json name"
        record("positional --json does not change output mode", positional_json)

        def gzip_alias():
            result = cli("create", "payload.bin", "-o", "archive.GZIP", "--json")
            assert result.returncode == 0, result.stderr.decode()
            assert gzip.decompress((root / "archive.GZIP").read_bytes()) == b"payload"
        record("gzip filename alias", gzip_alias)

        def archive_json(*arguments):
            result = cli(*arguments, "--json")
            assert result.returncode == 0, result.stderr.decode()
            return json.loads(result.stdout)

        def check_size_json(result, target):
            assert result["target_bytes"] == target
            assert result["target_percent"] is None
            assert result["error_percentage_points"] is None
            assert result["error_bytes"] == result["archive_bytes"] - target
            if result["source_bytes"]:
                assert math.isclose(result["ratio_percent"],
                                    result["archive_bytes"] * 100 / result["source_bytes"])
            else:
                assert result["ratio_percent"] is None

        (root / "large.bin").write_bytes(bytes(range(256)) * 16)
        (root / "other.bin").write_bytes(b"other data" * 173)
        (root / "empty.bin").touch()

        for names, target, size_options in (
            (("large.bin",), 12288, ("--target-size", "12KiB", "--size-tolerance=0")),
            (("large.bin", "other.bin"), 25001, ("--target-size=25001B", "--size-tolerance", "0")),
        ):
            def exact_zip(names=names, target=target, size_options=size_options):
                output = root / f"target-{target}.zip"
                plan = archive_json("plan", *names, "-o", output, *size_options)
                check_size_json(plan, target)
                assert plan["archive_bytes"] == target and plan["written"] is False
                assert not output.exists()
                created = archive_json("create", *names, "-o", output, *size_options)
                assert created == {**plan, "written": True}
                assert output.stat().st_size == target
                with zipfile.ZipFile(output) as archive:
                    assert sorted(archive.namelist()) == sorted(names)
                    assert archive.testzip() is None
                    assert all(archive.read(name) == (root / name).read_bytes() for name in names)
            record(f"exact byte target for ZIP with {len(names)} file(s)", exact_zip)

        def size_tolerance():
            output = root / "size-tolerance.zip"
            for command in ("plan", "create"):
                result = cli(command, "payload.bin", "-o", output, "--target-size", "1",
                             "--size-tolerance", "0", "--json")
                assert result.returncode == 2, result.stderr.decode()
                assert json.loads(result.stderr)["error"] == "tolerance"
                assert not output.exists() and not list(root.glob("*.tmp"))
            closest = archive_json("plan", "payload.bin", "-o", output, "--target-size", "1")
            assert closest["error_bytes"] > 0
            for delta in (0, -1):
                result = cli("plan", "payload.bin", "-o", output, "--json", "--target-size=1",
                             "--size-tolerance", closest["error_bytes"] + delta)
                assert result.returncode == (0 if delta == 0 else 2), result.stderr.decode()
                if delta:
                    assert json.loads(result.stderr)["error"] == "tolerance"
                else:
                    assert json.loads(result.stdout) == closest
        record("strict byte tolerance and inclusive tolerance boundary", size_tolerance)

        def conflicting_size_options():
            for options in (
                ("--target", "300", "--target-size=1KiB"),
                ("--maximize", "--target-size=1KiB"),
                ("--pure", "--target-size", "1KiB"),
                ("--tolerance", "-1", "--target-size=1KiB"),
                ("--size-tolerance=0",),
            ):
                result = cli("plan", "payload.bin", "-o", "conflict.zip", *options, "--json")
                error = json.loads(result.stderr)
                assert result.returncode == 2 and error["error"] == "argument", options
                detail = error["detail"]
                assert detail and ("--target-size" in detail or "--size-tolerance" in detail), options
        record("conflicting CLI size options", conflicting_size_options)

        def empty_tar_target():
            output = root / "empty-target.tar.gz"
            result = archive_json("create", "empty.bin", "-o", output, "--target-size", "4KiB",
                                  "--size-tolerance=0")
            check_size_json(result, 4096)
            assert result["source_bytes"] == 0 and result["stream_bytes"] >= 1536
            assert output.stat().st_size == 4096 and result["error_bytes"] == 0
            with tarfile.open(fileobj=io.BytesIO(gzip.decompress(output.read_bytes()))) as archive:
                assert archive.getnames() == ["empty.bin"]
                assert archive.extractfile("empty.bin").read() == b""
        record("byte target on an empty tar.gz input", empty_tar_target)

        def bloatli_target():
            output = root / "target.br"
            maximum = archive_json("plan", "large.bin", "-o", output)
            result = archive_json("create", "large.bin", "-o", output, "--target-size=6KiB",
                                  "--size-tolerance=1B")
            check_size_json(result, 6144)
            assert output.stat().st_size == result["archive_bytes"] < maximum["archive_bytes"]
            decoded = root / "target-decoded.bin"
            archive_json("decompress", output, "-o", decoded)
            assert decoded.read_bytes() == (root / "large.bin").read_bytes()
        record("Bloatli byte target overrides the default maximum", bloatli_target)

        def office_target():
            source, output = root / "size-source.docx", root / "size-output.docx"
            parts = {"[Content_Types].xml": b"<Types/>", "_rels/.rels": b"<Relationships/>",
                     "word/document.xml": b"<document>" + b"x" * 4096 + b"</document>"}
            with zipfile.ZipFile(source, "w", zipfile.ZIP_DEFLATED) as archive:
                for name, payload in parts.items():
                    archive.writestr(name, payload)
            result = archive_json("create", source, "-o", output, "--target-size=12KiB",
                                  "--size-tolerance=0")
            check_size_json(result, 12288)
            assert output.stat().st_size == 12288 and result["repacked_document"]
            assert result["source_bytes"] == source.stat().st_size
            with zipfile.ZipFile(output) as archive:
                assert sorted(archive.namelist()) == sorted(parts)
                assert all(archive.read(name) == payload for name, payload in parts.items())
        record("byte-size Office repack preserves every part", office_target)

        def size_argument_boundaries():
            for options in (("--target-size",), ("--target-size=1KiB", "--size-tolerance")):
                result = cli("plan", "payload.bin", "-o", "value.zip", "--lang", "en", *options, "--json")
                assert result.returncode == 2 and not result.stderr.startswith(b"{"), result.stderr.decode()
                result = cli("plan", "payload.bin", "-o", "value.zip", *options, "--lang", "--json")
                assert result.returncode == 2 and json.loads(result.stderr)["error"] == "number"
            names = ("--target-size", "--size-tolerance", "--json")
            for name in names:
                (root / name).write_bytes(name.encode())
            result = cli("create", "-o", "boundary.zip", "--lang", "en", "--target-size", "1",
                         "--", *names)
            assert result.returncode == 0, result.stderr.decode()
            stdout = result.stdout.replace(b"\r\n", b"\n")
            assert b"Target size: 1 B\n" in stdout and b"Difference from target: +" in stdout
            with zipfile.ZipFile(root / "boundary.zip") as archive:
                assert sorted(archive.namelist()) == sorted(names)
                assert all(archive.read(name) == name.encode() for name in names)
        record("option-like byte values and positional filenames", size_argument_boundaries)

        def ratio_json():
            for options, has_error in (((), True), (("--maximize",), False)):
                result = archive_json("plan", "payload.bin", "-o", "ratio.zip", *options)
                assert result["target_percent"] == 300 and result["target_bytes"] is None
                assert result["error_bytes"] is None
                ratio = result["archive_bytes"] * 100 / result["source_bytes"]
                assert math.isclose(result["ratio_percent"], ratio)
                if has_error:
                    assert math.isclose(result["error_percentage_points"], ratio - 300)
                else:
                    assert result["error_percentage_points"] is None
        record("ratio-mode JSON compatibility", ratio_json)

        for name, raw, valid, directory, crc in (
            ("empty-distance-tree", empty_dynamic(), True, False, 0),
            ("single-distance-code", empty_dynamic(distance_width=1), True, False, 0),
            ("incomplete-literal-tree", empty_dynamic(eob_width=2), False, False, 0),
            ("incomplete-distance-tree", empty_dynamic(distance_width=2), False, False, 0),
            ("incomplete-code-length-tree", empty_dynamic(incomplete_meta=True), False, False, 0),
            ("valid-compressed-directory", empty_dynamic(), True, True, 0),
            ("corrupt-directory-crc", empty_dynamic(), False, True, 1),
            ("truncated-directory-stream", b"", False, True, 0),
        ):
            def check_document(name=name, raw=raw, valid=valid, directory=directory, crc=crc):
                source, output = root / (name + ".docx"), root / (name + "-output.docx")
                document(source, raw, directory, crc)
                independently_valid = True
                try:
                    assert zlib.decompress(raw, -15) == b""
                    with zipfile.ZipFile(source) as archive:
                        for entry in archive.namelist():
                            archive.read(entry)
                except (zipfile.BadZipFile, zlib.error):
                    independently_valid = False
                assert independently_valid == valid, "Bad independent test fixture"
                result = cli("create", source, "-o", output, "--json")
                if valid:
                    assert result.returncode == 0, result.stderr.decode()
                    with zipfile.ZipFile(source) as before, zipfile.ZipFile(output) as after:
                        assert before.namelist() == after.namelist()
                        assert all(before.read(n) == after.read(n) for n in before.namelist())
                else:
                    assert result.returncode != 0, "Accepted an OPC stream rejected by Python/zlib"
                    assert json.loads(result.stderr)["error"] == "document_invalid", result.stderr.decode()
                    assert not output.exists(), "Invalid document left an output"
                assert not list(root.glob("*.tmp")), "Left a partial output"
            record(name, check_document)

        # --- ZIP/OPC input compatibility: DEFLATE block types, data
        # descriptors, and ZIP64 structures, each independently verified.
        def roundtrip_ok(source, output, main_data, timeout=30):
            """Evihcra must re-package the document, preserving every part."""
            result = cli("create", source, "-o", output, "--json", timeout=timeout)
            assert result.returncode == 0, result.stderr.decode()
            with zipfile.ZipFile(source) as before, zipfile.ZipFile(output) as after:
                assert before.namelist() == after.namelist()
                assert all(before.read(n) == after.read(n) for n in before.namelist())
            with zipfile.ZipFile(output) as after:
                assert after.read("word/document.xml") == main_data
            assert not list(root.glob("*.tmp")), "Left a partial output"

        def check_input_fixture(name, build, main_data, expect_valid=True,
                                expect_error="document_invalid"):
            """Independently verify the fixture, then check Evihcra behavior."""
            source, output = root / (name + ".docx"), root / (name + "-output.docx")
            build(source)
            try:
                with zipfile.ZipFile(source) as archive:
                    assert archive.testzip() is None
                    for entry in archive.namelist():
                        if entry == "word/document.xml":
                            assert archive.read(entry) == main_data
                independently_valid = True
            except (zipfile.BadZipFile, zlib.error, AssertionError):
                independently_valid = False
            assert independently_valid == expect_valid, "Bad independent test fixture"
            if expect_valid:
                roundtrip_ok(source, output, main_data)
            else:
                result = cli("create", source, "-o", output, "--json")
                assert result.returncode != 0, "Accepted invalid input"
                assert json.loads(result.stderr)["error"] == expect_error, result.stderr.decode()
                assert not output.exists(), "Invalid document left an output"
                assert not list(root.glob("*.tmp")), "Left a partial output"

        # A non-trivial document body so each DEFLATE block type is exercised.
        doc_body = b"<w:document>" + b"x" * 4096 + b"</w:document>"
        doc_dynamic = b"<w:document>Evihcra" + b"x" * 4096 + b"</w:document>"

        def check_btype(name, stream, expected_btype, data):
            assert deflate_btype(stream) == (1, expected_btype), \
                f"{name}: fixture is not BTYPE={expected_btype}"
            assert zlib.decompress(stream, -15) == data, f"{name}: fixture does not inflate"
            def build(source):
                opc_input(source, data, stream)
            check_input_fixture(name, build, data)

        def btype_stored():
            check_btype("deflate-stored-block", deflate_stored_block(doc_body), 0, doc_body)
        record("deflate-stored-block (BTYPE=0)", btype_stored)

        def btype_fixed():
            check_btype("deflate-fixed-huffman", deflate_fixed_block(doc_body), 1, doc_body)
        record("deflate-fixed-huffman (BTYPE=1)", btype_fixed)

        # Dynamic Huffman (BTYPE=2) is already exercised by empty_dynamic();
        # confirm a non-empty dynamic stream also round-trips.
        compressor = zlib.compressobj(level=6, wbits=-15)
        dynamic = compressor.compress(doc_dynamic) + compressor.flush()
        assert deflate_btype(dynamic) == (1, 2), "dynamic fixture is not BTYPE=2"

        def btype_dynamic():
            check_btype("deflate-dynamic-nonempty", dynamic, 2, doc_dynamic)
        record("deflate-dynamic-nonempty (BTYPE=2)", btype_dynamic)

        # Data descriptor (General Purpose Bit Flag bit 3) with a real descriptor.
        def descriptor_ok():
            def build(source):
                opc_input(source, doc_dynamic, dynamic, bit3=True)
            # Verify the fixture actually sets bit 3 and carries a real data
            # descriptor, not merely the flag.
            source, _ = root / "data-descriptor-bit3.docx", root / "data-descriptor-bit3-output.docx"
            build(source)
            blob = source.read_bytes()
            # Scan local headers to reach the main part and its flags.
            cursor, main_flags = 0, None
            while cursor < len(blob):
                if blob[cursor:cursor + 4] != struct.pack("<I", 0x04034B50):
                    break
                lname_len = struct.unpack("<H", blob[cursor + 26:cursor + 28])[0]
                lextra_len = struct.unpack("<H", blob[cursor + 28:cursor + 30])[0]
                lname = blob[cursor + 30:cursor + 30 + lname_len]
                if lname == b"word/document.xml":
                    main_flags = struct.unpack("<H", blob[cursor + 6:cursor + 8])[0]
                    descriptor_at = cursor + 30 + lname_len + lextra_len + len(dynamic)
                    # Data descriptor: signature + crc + compressed + uncompressed.
                    sig, d_crc, d_csize, d_usize = struct.unpack(
                        "<IIII", blob[descriptor_at:descriptor_at + 16])
                    assert sig == 0x08074B50, "fixture has no data descriptor signature"
                    assert d_crc == binascii.crc32(doc_dynamic) & 0xFFFFFFFF, \
                        "data descriptor CRC is wrong"
                    assert d_csize == len(dynamic), "data descriptor compressed size is wrong"
                    assert d_usize == len(doc_dynamic), "data descriptor uncompressed size is wrong"
                    break
                ldata_len = struct.unpack("<I", blob[cursor + 18:cursor + 22])[0]
                cursor += 30 + lname_len + lextra_len + ldata_len
            assert main_flags is not None, "main local header not found"
            assert main_flags & 0x08, "fixture does not set bit 3"
            check_input_fixture("data-descriptor-bit3", build, doc_dynamic)
        record("data-descriptor bit 3 round-trip", descriptor_ok)

        def descriptor_wrong_crc():
            def build(source):
                opc_input(source, doc_dynamic, dynamic, bit3=True,
                          central_crc=(binascii.crc32(doc_dynamic) & 0xFFFFFFFF) ^ 1)
            check_input_fixture("data-descriptor-wrong-crc", build,
                                doc_dynamic, expect_valid=False)
        record("data descriptor rejects corrupt CRC", descriptor_wrong_crc)

        # ZIP64 Extra Field (header ID 0x0001) with real 0xFFFFFFFF placeholders.
        def central_main_entry(blob):
            """Return (name, flags, method, crc, csize, usize, extra, offset) of
            the word/document.xml central-directory entry."""
            # EOCD is the final structure (comment length is zero here).
            assert len(blob) >= 22, "document too short"
            eocd = len(blob) - 22
            assert struct.unpack("<I", blob[eocd:eocd + 4])[0] == 0x06054B50, "no EOCD"
            central_start = struct.unpack("<I", blob[eocd + 16:eocd + 20])[0]
            central = blob[central_start:]
            cursor = 0
            while cursor < len(central):
                if central[cursor:cursor + 4] != struct.pack("<I", 0x02014B50):
                    break
                (sig, made, need, flags, method, mtime, mdate) = struct.unpack(
                    "<IHHHHHH", central[cursor:cursor + 16])
                crc, csize, usize = struct.unpack("<III", central[cursor + 16:cursor + 28])
                name_len, extra_len, comment_len = struct.unpack(
                    "<HHH", central[cursor + 28:cursor + 34])
                offset = struct.unpack("<I", central[cursor + 42:cursor + 46])[0]
                name = central[cursor + 46:cursor + 46 + name_len]
                extra = central[cursor + 46 + name_len:cursor + 46 + name_len + extra_len]
                if name == b"word/document.xml":
                    return (name, flags, method, crc, csize, usize, extra, offset, need)
                cursor += 46 + name_len + extra_len + comment_len
            raise AssertionError("word/document.xml not found in central directory")

        def main_local_header(blob):
            """Return (version_needed, flags, offset) of the word/document.xml
            local file header."""
            cursor = 0
            while cursor < len(blob):
                if blob[cursor:cursor + 4] != struct.pack("<I", 0x04034B50):
                    break
                name_len = struct.unpack("<H", blob[cursor + 26:cursor + 28])[0]
                extra_len = struct.unpack("<H", blob[cursor + 28:cursor + 30])[0]
                lname = blob[cursor + 30:cursor + 30 + name_len]
                if lname == b"word/document.xml":
                    version_needed = struct.unpack("<H", blob[cursor + 4:cursor + 6])[0]
                    flags = struct.unpack("<H", blob[cursor + 6:cursor + 8])[0]
                    return version_needed, flags, cursor
                data_size = struct.unpack("<I", blob[cursor + 18:cursor + 22])[0]
                cursor += 30 + name_len + extra_len + data_size
            raise AssertionError("word/document.xml local header not found")

        def zip64_unpacked():
            def build(source):
                opc_input(source, doc_dynamic, dynamic, zip64_unpacked=True)
            source, _ = root / "zip64-extra-unpacked-size.docx", root / "zip64-extra-unpacked-size-output.docx"
            build(source)
            blob = source.read_bytes()
            name, flags, method, crc, csize, usize, extra, offset, cneed = central_main_entry(blob)
            assert cneed == 45, f"central version needed is {cneed}, not 45"
            lneed, _, _ = main_local_header(blob)
            assert lneed == 45, f"local version needed is {lneed}, not 45"
            assert usize == 0xFFFFFFFF, "central size is not the ZIP64 placeholder"
            assert extra, "ZIP64 extra field is absent"
            hdr, data_size = struct.unpack("<HH", extra[:4])
            assert hdr == 0x0001, f"ZIP64 extra id is {hdr:#x}, not 0x0001"
            assert data_size == 8, f"ZIP64 extra size is {data_size}, not 8"
            assert struct.unpack("<Q", extra[4:12])[0] == len(doc_dynamic), \
                "ZIP64 extra uncompressed size is wrong"
            check_input_fixture("zip64-extra-unpacked-size", build, doc_dynamic)
        record("zip64 extra field uncompressed size", zip64_unpacked)

        def zip64_compressed():
            def build(source):
                opc_input(source, doc_dynamic, dynamic, zip64_compressed=True)
            source, _ = root / "zip64-extra-compressed-size.docx", root / "zip64-extra-compressed-size-output.docx"
            build(source)
            blob = source.read_bytes()
            name, flags, method, crc, csize, usize, extra, offset, cneed = central_main_entry(blob)
            assert cneed == 45, f"central version needed is {cneed}, not 45"
            lneed, _, _ = main_local_header(blob)
            assert lneed == 45, f"local version needed is {lneed}, not 45"
            assert csize == 0xFFFFFFFF, "central compressed size is not the ZIP64 placeholder"
            assert usize == len(doc_dynamic), "central uncompressed size should be the actual value"
            assert extra, "ZIP64 extra field is absent"
            hdr, data_size = struct.unpack("<HH", extra[:4])
            assert hdr == 0x0001, f"ZIP64 extra id is {hdr:#x}, not 0x0001"
            assert data_size == 8, f"ZIP64 extra size is {data_size}, not 8"
            assert struct.unpack("<Q", extra[4:12])[0] == len(dynamic), \
                "ZIP64 extra compressed size is wrong"
            check_input_fixture("zip64-extra-compressed-size", build, doc_dynamic)
        record("zip64 extra field compressed size", zip64_compressed)

        def zip64_offset():
            def build(source):
                opc_input(source, doc_dynamic, dynamic, zip64_offset=True)
            source, _ = root / "zip64-extra-offset.docx", root / "zip64-extra-offset-output.docx"
            build(source)
            blob = source.read_bytes()
            name, flags, method, crc, csize, usize, extra, offset, cneed = central_main_entry(blob)
            assert cneed == 45, f"central version needed is {cneed}, not 45"
            lneed, _, real_offset = main_local_header(blob)
            assert lneed == 45, f"local version needed is {lneed}, not 45"
            assert offset == 0xFFFFFFFF, "central offset is not the ZIP64 placeholder"
            assert extra, "ZIP64 extra field is absent"
            hdr, data_size = struct.unpack("<HH", extra[:4])
            assert hdr == 0x0001, f"ZIP64 extra id is {hdr:#x}, not 0x0001"
            assert data_size == 8, f"ZIP64 extra size is {data_size}, not 8"
            # The stored extra value must equal the real local-header offset.
            assert struct.unpack("<Q", extra[4:12])[0] == real_offset, \
                "ZIP64 extra offset does not match the real local header offset"
            check_input_fixture("zip64-extra-offset", build, doc_dynamic)
        record("zip64 extra field local offset", zip64_offset)

        def zip64_combined():
            def build(source):
                opc_input(source, doc_dynamic, dynamic, zip64_unpacked=True,
                          zip64_compressed=True, zip64_offset=True)
            source, _ = root / "zip64-extra-combined.docx", root / "zip64-extra-combined-output.docx"
            build(source)
            blob = source.read_bytes()
            name, flags, method, crc, csize, usize, extra, offset, cneed = central_main_entry(blob)
            assert cneed == 45, f"central version needed is {cneed}, not 45"
            lneed, _, real_offset = main_local_header(blob)
            assert lneed == 45, f"local version needed is {lneed}, not 45"
            # All three central-directory fields must be ZIP64 placeholders.
            assert usize == 0xFFFFFFFF, "central uncompressed size is not a placeholder"
            assert csize == 0xFFFFFFFF, "central compressed size is not a placeholder"
            assert offset == 0xFFFFFFFF, "central offset is not a placeholder"
            assert extra, "ZIP64 extra field is absent"
            hdr, data_size = struct.unpack("<HH", extra[:4])
            assert hdr == 0x0001, f"ZIP64 extra id is {hdr:#x}, not 0x0001"
            assert data_size == 24, f"ZIP64 extra size is {data_size}, not 24"
            # Exactly three 64-bit values, in APPNOTE order.
            u64, c64, o64 = struct.unpack("<QQQ", extra[4:28])
            assert u64 == len(doc_dynamic), "ZIP64 extra uncompressed size is wrong"
            assert c64 == len(dynamic), "ZIP64 extra compressed size is wrong"
            assert o64 == real_offset, "ZIP64 extra offset is wrong"
            check_input_fixture("zip64-extra-combined", build, doc_dynamic)
        record("zip64 extra field all placeholders", zip64_combined)

        # ZIP64 EOCD + locator via a real >65535-entry OPC document.
        def zip64_eocd():
            source, output = root / "zip64-eocd.docx", root / "zip64-eocd-output.docx"
            zip64_many_members(source, 65536)
            with zipfile.ZipFile(source) as archive:
                assert len(archive.infolist()) == 65536
                assert archive.testzip() is None
                assert archive.read("word/document.xml") == b"<w:document/>"
            roundtrip_ok(source, output, b"<w:document/>", timeout=90)
        record("zip64 EOCD + locator (65536 entries)", zip64_eocd)

        # --- ZIP/OPC input compatibility: Central Directory entry order is
        # independent of the physical Local File Header order (APPNOTE 6.3.9 §4.4.1.3).
        def zip_central_directory_order():
            source, output = root / "central-directory-order.docx", root / "central-directory-order-output.docx"
            central_order = ["word/document.xml", "[Content_Types].xml", "_rels/.rels"]
            local_order = ["[Content_Types].xml", "_rels/.rels", "word/document.xml"]
            stream = zip_central_order_input(source, doc_body, central_order)
            blob = source.read_bytes()
            expected = {"[Content_Types].xml": b"<Types/>",
                        "_rels/.rels": b"<Relationships/>",
                        "word/document.xml": doc_body}

            with zipfile.ZipFile(source) as archive:
                # 1. Python's zipfile accepts the archive.
                assert archive.testzip() is None
                # 2. infolist() reports the intended Central Directory order.
                assert [e.filename for e in archive.infolist()] == central_order
                # 3. header_offset values demonstrate physical order differs, and
                #    each central entry points at the matching local header.
                assert [e.filename for e in sorted(archive.infolist(), key=lambda e: e.header_offset)] == local_order
                for info in archive.infolist():
                    start = info.header_offset
                    assert blob[start:start + 4] == struct.pack("<I", 0x04034B50)
                    name_len = struct.unpack("<H", blob[start + 26:start + 28])[0]
                    assert blob[start + 30:start + 30 + name_len] == info.filename.encode()
                    # 4. Every entry can be read and matches its expected bytes.
                    assert archive.read(info.filename) == expected[info.filename]
                    assert info.CRC == binascii.crc32(expected[info.filename]) & 0xFFFFFFFF
                    assert info.file_size == len(expected[info.filename])
                    if info.filename == "word/document.xml":
                        assert info.compress_type == zipfile.ZIP_DEFLATED
                        assert info.compress_size == len(stream)
                    else:
                        assert info.compress_type == zipfile.ZIP_STORED
                        assert info.compress_size == len(expected[info.filename])

            # Physical local headers, read directly from the blob, stay put.
            cursor, physical = 0, []
            while cursor + 30 <= len(blob):
                if blob[cursor:cursor + 4] != struct.pack("<I", 0x04034B50):
                    break
                name_len = struct.unpack("<H", blob[cursor + 26:cursor + 28])[0]
                extra_len = struct.unpack("<H", blob[cursor + 28:cursor + 30])[0]
                csize = struct.unpack("<I", blob[cursor + 18:cursor + 22])[0]
                physical.append(blob[cursor + 30:cursor + 30 + name_len].decode())
                cursor += 30 + name_len + extra_len + csize
            assert physical == local_order, "physical local file header order changed"
            assert physical != central_order, "fixture must exercise CD/local order mismatch"

            # The DEFLATE stream is non-empty and genuine.
            assert len(stream) > 0 and zlib.decompress(stream, -15) == doc_body

            result = cli("create", source, "-o", output, "--json")
            assert result.returncode == 0, result.stderr.decode()
            with zipfile.ZipFile(output) as archive:
                assert archive.testzip() is None
                assert sorted(archive.namelist()) == sorted(expected)
                assert all(archive.read(name) == data for name, data in expected.items())
            assert not list(root.glob("*.tmp")), "Left a temporary file"
        record("central directory order independent of local file header order", zip_central_directory_order)

    report = {"status": "PASS" if all(c["status"] == "PASS" for c in cases) else "FAIL",
              "exe_sha256": hashlib.sha256(exe.read_bytes()).hexdigest(), "cases": cases}
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2), encoding="utf-8")
    print(json.dumps(report, indent=2))
    raise SystemExit(0 if report["status"] == "PASS" else 1)


if __name__ == "__main__":
    main()
