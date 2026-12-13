#!/usr/bin/env python3
"""Generate and independently verify a deterministic corpus of pathological archives.

The corpus is a test-fixture product for decompression libraries and archive CI:
it packs legal but edge-case inputs (empty files, 1-byte files, zero/random/
repetitive data, nested Unicode trees, tens of thousands of members, ZIP64,
every encryption tier, header encryption, ratio floors and Brotli quality
levels) through the Evihcra CLI, then decodes every archive with an independent
decoder (7-Zip and/or the Python standard library + brotli) and compares every
member's SHA-256 against the source fixture.

Each run writes:
  <out>/fixtures/   the exact source tree used for generation
  <out>/samples/    one archive per case
  <out>/manifest.json  per-sample format, options, password, member hashes,
                      archive size/hash, decoder evidence and notes

Archive sizes and member content are verified independently of the encoder's
JSON. Fixture contents are deterministic; encrypted archives keep fresh
random salts and IVs. Python 3.9+ is required. The optional ``brotli`` package
and 7-Zip are needed for a complete decode pass. Generation records missing
decoders as skips; ``--check`` exits nonzero if any generated sample cannot
be decoded. Only check corpora generated locally by this tool.

Examples:
  python3 tools/corpus_gen.py --exe build/baseline/evihcra-cli --out build/corpus
  python3 tools/corpus_gen.py --profile full --out build/corpus-full
  python3 tools/corpus_gen.py --check build/corpus
"""
import argparse
import bz2
import gzip
import hashlib
import io
import json
import lzma
import os
import platform
import random
import re
import shutil
import subprocess
import tarfile
import tempfile
import zipfile
import zlib
from datetime import datetime, timezone
from pathlib import Path

GENERATOR_VERSION = "0.1.0"
DEFAULT_PASSWORD = "corpus-pass-2026"
SEED_DEFAULT = 20261213

EXTENSIONS = {
    "zip": "zip",
    "7z": "7z",
    "gzip": "gz",
    "zlib": "zlib",
    "xz": "xz",
    "bz2": "bz2",
    "tar.gz": "tar.gz",
    "tar.xz": "tar.xz",
    "tar.zlib": "tar.zlib",
    "tar.bz2": "tar.bz2",
    "br": "br",
    "tar.br": "tar.br",
}
SINGLE_STREAM_FORMATS = ["gzip", "zlib", "xz", "bz2", "br"]
TAR_FORMATS = ["tar.gz", "tar.xz", "tar.zlib", "tar.bz2", "tar.br"]
ARCHIVE_FORMATS = ["zip", "7z"]
ALL_FORMATS = SINGLE_STREAM_FORMATS + TAR_FORMATS + ARCHIVE_FORMATS

ZIP_ENCRYPTION_DELTA = {"zipcrypto": 12, "aes128": 42, "aes192": 46, "aes256": 50}

PROFILES = {
    "smoke": {
        "fixtures": ["empty", "one", "random-128k", "repeat-256k"],
        "formats": ["zip", "7z", "gzip", "xz", "br"],
        "tree": False,
        "ratio_levels": False,
        "encryption_tiers": ["aes256"],
        "header_encryption": True,
        "brotli_quality": False,
        "mtime_source": False,
        "many_members": 0,
        "crafted": True,
        "unicode_password": False,
        "big_fixtures": False,
        "target_size": False,
    },
    "standard": {
        "fixtures": ["empty", "one", "zeros-128k", "random-128k", "repeat-256k"],
        "formats": ALL_FORMATS,
        "tree": True,
        "ratio_levels": True,
        "encryption_tiers": ["aes128", "aes192", "aes256", "zipcrypto"],
        "header_encryption": True,
        "brotli_quality": True,
        "mtime_source": True,
        "many_members": 2000,
        "crafted": True,
        "unicode_password": False,
        "big_fixtures": False,
        "target_size": False,
    },
    "full": {
        "fixtures": ["empty", "one", "zeros-128k", "random-128k", "repeat-256k"],
        "formats": ALL_FORMATS,
        "tree": True,
        "ratio_levels": True,
        "encryption_tiers": ["aes128", "aes192", "aes256", "zipcrypto"],
        "header_encryption": True,
        "brotli_quality": True,
        "mtime_source": True,
        "many_members": 65536,
        "crafted": True,
        "unicode_password": True,
        "big_fixtures": True,
        "target_size": True,
    },
}


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def sha256_file(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def posix_rel(path, start):
    return path.relative_to(start).as_posix()


def run_command(argv, timeout=300, stdin_data=None):
    kwargs = {"capture_output": True, "timeout": timeout}
    if stdin_data is not None:
        kwargs["input"] = stdin_data
    else:
        kwargs["stdin"] = subprocess.DEVNULL
    return subprocess.run(argv, **kwargs)


def detect_sevenzip(explicit):
    candidate = explicit or shutil.which("7z") or shutil.which("7zz")
    if candidate is None and os.name == "nt" and os.environ.get("ProgramFiles"):
        candidate = Path(os.environ["ProgramFiles"]) / "7-Zip" / "7z.exe"
    if candidate is None or not Path(candidate).is_file():
        return None, None
    candidate = str(Path(candidate).resolve())
    try:
        proc = run_command([candidate], timeout=30)
        if proc.returncode != 0:
            return None, None
        text = (proc.stdout + proc.stderr).decode("utf-8", "replace")
        match = re.search(r"7-Zip(?: \[64\])?\s+([0-9.]+)", text)
        return candidate, match.group(1) if match else "unknown"
    except (subprocess.SubprocessError, OSError):
        return None, None


def detect_brotli():
    try:
        import brotli  # type: ignore

        return brotli, getattr(brotli, "__version__", "unknown")
    except ImportError:
        return None, None


def detect_cli_version(exe):
    try:
        proc = run_command([str(exe), "--version"], timeout=30)
        return proc.stdout.decode("utf-8", "replace").strip().splitlines()[0].strip()
    except (subprocess.SubprocessError, OSError, IndexError):
        return "unknown"


def detect_capabilities(exe):
    """Parse `evihcra-cli formats` JSON. Empty dict when unavailable.

    The generator must stay runnable against an older CLI that lacks some
    encryption tiers (e.g. AES-128/192 before the tier PR lands): unsupported
    cases are recorded as ``skipped`` instead of failing the whole corpus.
    """
    try:
        proc = run_command([str(exe), "formats"], timeout=30)
        if proc.returncode != 0:
            return {}
        data = json.loads(proc.stdout.decode("utf-8", "replace"))
        return data if isinstance(data, dict) else {}
    except (subprocess.SubprocessError, json.JSONDecodeError, OSError):
        return {}


# ---------------------------------------------------------------------------
# Fixture generation
# ---------------------------------------------------------------------------


def write_fixture_file(fixtures_dir, fixture_id, relative, data):
    relative = Path(relative)
    path = fixtures_dir / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
    return {
        "id": fixture_id,
        "path": relative.as_posix(),
        "kind": "file",
        "bytes": len(data),
        "sha256": sha256_bytes(data),
    }


def repeat_fixture(size):
    pattern = b"Evihcra-corpus-2026-deterministic-pattern-0123456789-"
    copies, remainder = divmod(size, len(pattern))
    return pattern * copies + pattern[:remainder]


def build_fixtures(out_dir, seed, profile):
    fixtures_dir = out_dir / "fixtures"
    fixtures_dir.mkdir(parents=True, exist_ok=True)
    rng = random.Random(seed)
    records = []

    records.append(write_fixture_file(fixtures_dir, "empty", "empty.bin", b""))
    records.append(write_fixture_file(fixtures_dir, "one", "one.bin", b"\xff"))
    records.append(write_fixture_file(fixtures_dir, "zeros-128k", "zeros-128k.bin", b"\x00" * 131072))
    random_128k = bytes(rng.randrange(256) for _ in range(131072))
    records.append(write_fixture_file(fixtures_dir, "random-128k", "random-128k.bin", random_128k))
    records.append(write_fixture_file(fixtures_dir, "repeat-256k", "repeat-256k.bin", repeat_fixture(256 << 10)))

    if profile["big_fixtures"]:
        random_1m = bytes(rng.randrange(256) for _ in range(1 << 20))
        records.append(write_fixture_file(fixtures_dir, "random-1m", "random-1m.bin", random_1m))
        records.append(write_fixture_file(fixtures_dir, "repeat-1m", "repeat-1m.bin", repeat_fixture(1 << 20)))

    # Nested Unicode tree: empty files, CJK + spaces, deep directories.
    tree = fixtures_dir / "mixed-tree"
    tree.mkdir(exist_ok=True)
    tree_files = {
        "readme.txt": "Evihcra corpus mixed tree\n".encode(),
        "empty.txt": b"",
        "data.bin": bytes(rng.randrange(256) for _ in range(4096)),
        "sub/中文 文件名.txt": "中文文件名与空格\n".encode("utf-8"),
        "sub/deep/notes.md": "# notes\n\n嵌套目录与 Unicode 名称。\n".encode("utf-8"),
        "sub/zeros.bin": b"\x00" * 8192,
    }
    for relative, data in tree_files.items():
        records.append(write_fixture_file(fixtures_dir, f"tree:{relative}",
                                          Path("mixed-tree") / relative, data))
    (tree / "empty-dir").mkdir(exist_ok=True)

    # Many-member tree (ZIP64 at >= 65535 entries).
    many_members = profile["many_members"]
    if many_members:
        many = fixtures_dir / "many"
        many.mkdir(exist_ok=True)
        for index in range(many_members):
            (many / f"f{index:05d}.bin").write_bytes(bytes([index & 0xFF]) * 8)
        records.append({
            "id": "many",
            "path": "many",
            "kind": "tree",
            "bytes": many_members * 8,
            "sha256": None,
            "members": many_members,
        })

    # Pin mtimes so --mtime source runs stay reproducible.
    fixed_mtime = datetime(2026, 12, 13, 0, 0, 0, tzinfo=timezone.utc).timestamp()
    for path in fixtures_dir.rglob("*"):
        os.utime(path, (fixed_mtime, fixed_mtime))

    return fixtures_dir, records


def expected_members(fixtures_dir, fixture_id, fixture_records):
    """Return {archive member path: bytes} for a fixture id."""
    if fixture_id == "mixed-tree":
        root = fixtures_dir / "mixed-tree"
        result = {}
        for path in sorted(root.rglob("*")):
            if path.is_file():
                result[posix_rel(path, root.parent)] = path.read_bytes()
        return result
    if fixture_id == "many":
        root = fixtures_dir / "many"
        result = {}
        for path in sorted(root.rglob("*")):
            if path.is_file():
                result[posix_rel(path, root.parent)] = path.read_bytes()
        return result
    record = next(item for item in fixture_records if item["id"] == fixture_id)
    path = fixtures_dir / record["path"]
    return {path.name: path.read_bytes()}


# ---------------------------------------------------------------------------
# Case matrix
# ---------------------------------------------------------------------------


def cli_case(case_id, fixture_id, fmt, options, password=None, tags=None,
            size_model=None, notes=None):
    return {
        "kind": "cli",
        "id": case_id,
        "fixture": fixture_id,
        "format": fmt,
        "options": options,
        "password": password,
        "tags": tags or [],
        "size_model_hint": size_model,
        "notes": notes or [],
    }


def skip_case(case_id, fixture_id, fmt, reason, tags=None):
    """A case the installed CLI cannot perform; recorded as skipped."""
    return {
        "kind": "skip",
        "id": case_id,
        "fixture": fixture_id,
        "format": fmt,
        "options": [],
        "password": None,
        "tags": tags or ["capability-skip"],
        "size_model_hint": None,
        "notes": [reason],
        "reason": reason,
    }


def build_cases(profile, capabilities=None):
    capabilities = capabilities or {}
    file_fixtures = profile["fixtures"]
    supported_zip = set((capabilities.get("encryption") or {}).get("zip") or [])
    supported_7z = set((capabilities.get("encryption") or {}).get("7z") or [])
    header_supported = "7z" in (capabilities.get("header_encryption") or [])

    cases = []
    # A. Every single-file fixture across every format at the exact floor target.
    for fixture_id in file_fixtures:
        for fmt in profile["formats"]:
            options = ["--target", "1", "--mtime", "fixed"]
            if fmt in ("br", "tar.br") and profile["brotli_quality"]:
                options += ["-q", "11"]
            cases.append(cli_case(
                f"{fixture_id}-{fmt.replace('.', '')}-t1", fixture_id, fmt, options,
                tags=["floor-target"],
            ))

    # B. Nested Unicode tree in multi-member / tar formats.
    if profile["tree"]:
        for fmt in ("zip", "7z", "tar.gz", "tar.xz", "tar.br"):
            options = ["--target", "1", "--mtime", "fixed"]
            if fmt == "tar.br":
                options += ["-q", "11"]
            cases.append(cli_case(
                f"mixed-tree-{fmt.replace('.', '')}-t1", "mixed-tree", fmt, options,
                tags=["tree", "unicode-names"],
            ))

    # C. Archives encoded for a 300% target must still round-trip.
    if profile["ratio_levels"]:
        for fmt in ("zip", "7z", "gzip", "xz", "br"):
            options = ["--target", "300", "--mtime", "fixed"]
            if fmt == "br":
                options += ["-q", "11"]
            cases.append(cli_case(
                f"repeat-256k-{fmt.replace('.', '')}-t300", "repeat-256k", fmt, options,
                tags=["ratio-target"],
            ))

    # D. Encryption tiers (ZIP AES-128/192/256 + ZipCrypto, 7z AES-256).
    for tier in profile["encryption_tiers"]:
        if supported_zip and tier not in supported_zip:
            cases.append(skip_case(
                f"repeat-256k-zip-{tier}", "repeat-256k", "zip",
                f"installed CLI formats JSON does not list ZIP encryption '{tier}' "
                "(AES-128/192 tiers arrive with the ZIP AES tier PR)",
                tags=["encryption", "zip", "capability-skip"],
            ))
            continue
        cases.append(cli_case(
            f"repeat-256k-zip-{tier}", "repeat-256k", "zip",
            ["--target", "1", "--mtime", "fixed", "--encryption", tier],
            password=DEFAULT_PASSWORD,
            tags=["encryption", "zip"],
            size_model={"kind": "zip_encryption_delta", "expected_delta": ZIP_ENCRYPTION_DELTA[tier]},
            notes=[
                "ZipCrypto is weak legacy encryption; use AES-256 for new archives."
                if tier == "zipcrypto" else
                f"WinZip AES-{tier[-3:]} AE-2; Python zipfile cannot decrypt AES, verified with 7-Zip.",
            ],
        ))
    if supported_7z and "aes256" not in supported_7z:
        cases.append(skip_case(
            "repeat-256k-7z-aes256", "repeat-256k", "7z",
            "installed CLI formats JSON does not list 7z AES-256 encryption",
            tags=["encryption", "7z", "capability-skip"],
        ))
    else:
        cases.append(cli_case(
            "repeat-256k-7z-aes256", "repeat-256k", "7z",
            ["--target", "1", "--mtime", "fixed", "--encryption", "aes256"],
            password=DEFAULT_PASSWORD, tags=["encryption", "7z"],
            notes=["7z AES-256 file-data encryption; member names stay visible without password."],
        ))
    if profile["tree"]:
        cases.append(cli_case(
            "mixed-tree-zip-aes256", "mixed-tree", "zip",
            ["--target", "1", "--mtime", "fixed", "--encryption", "aes256"],
            password=DEFAULT_PASSWORD, tags=["encryption", "tree"],
        ))
        cases.append(cli_case(
            "mixed-tree-7z-aes256", "mixed-tree", "7z",
            ["--target", "1", "--mtime", "fixed", "--encryption", "aes256"],
            password=DEFAULT_PASSWORD, tags=["encryption", "tree"],
        ))

    # E. 7z header encryption (issue #28): names hidden without password.
    if profile["header_encryption"]:
        for fixture_id in ("repeat-256k", "mixed-tree"):
            case_id = f"{fixture_id}-7z-header"
            if not header_supported:
                cases.append(skip_case(
                    case_id, fixture_id, "7z",
                    "installed CLI formats JSON does not list header encryption for 7z",
                    tags=["encryption", "header-encryption", "capability-skip"],
                ))
                continue
            cases.append(cli_case(
                case_id, fixture_id, "7z",
                ["--target", "1", "--mtime", "fixed", "--encryption", "aes256",
                 "--encrypt-header"],
                password=DEFAULT_PASSWORD, tags=["encryption", "header-encryption"],
                size_model={"kind": "seven_header_overhead",
                            "baseline_sample": f"{fixture_id}-7z-aes256",
                            "formula": "(align16(H)-H)+51+varint(pack_pos)+varint(pack_size)+varint(H)",
                            "reference": "tests/bounds_proof.py block 9"},
                notes=["Without the password 7z cannot list member names; wrong password is rejected."],
            ))

    # F. Brotli quality 0 (fastest) vs explicit q11 (full distance trees).
    if profile["brotli_quality"]:
        for fmt in ("br", "tar.br"):
            cases.append(cli_case(
                f"repeat-256k-{fmt.replace('.', '')}-q0", "repeat-256k", fmt,
                ["--target", "1", "--mtime", "fixed", "-q", "0"],
                tags=["brotli-quality"],
                notes=["Brotli quality 0; q11 floor case exercises full distance-tree construction."],
            ))

    # G. --mtime source preserves fixture timestamps.
    if profile["mtime_source"]:
        for fmt in ("zip", "7z"):
            cases.append(cli_case(
                f"repeat-256k-{fmt}-msrc", "repeat-256k", fmt,
                ["--target", "1", "--mtime", "source"],
                tags=["mtime-source"],
            ))

    # H. Many members -> ZIP64 entry count.
    if profile["many_members"]:
        for fmt in ("zip", "7z"):
            cases.append(cli_case(
                f"many-{fmt}-t1", "many", fmt,
                ["--target", "1", "--mtime", "fixed"],
                tags=["many-members", "zip64" if profile["many_members"] >= 65535 else "many-members"],
                notes=[
                    f"{profile['many_members']} members; ZIP64 EOCD/records are required at >= 65535 entries."
                    if profile["many_members"] >= 65535 else
                    f"{profile['many_members']} members (below the 65535 ZIP64 threshold).",
                ],
            ))

    # I. Full-profile extras: large fixtures, Unicode password on 7z, target-size.
    if profile["big_fixtures"]:
        for fixture_id in ("random-1m", "repeat-1m"):
            for fmt in ("zip", "7z", "gzip", "xz", "br"):
                options = ["--target", "1", "--mtime", "fixed"]
                if fmt == "br":
                    options += ["-q", "11"]
                cases.append(cli_case(
                    f"{fixture_id}-{fmt.replace('.', '')}-t1", fixture_id, fmt, options,
                    tags=["large-fixture"],
                ))
    if profile["unicode_password"]:
        cases.append(cli_case(
            "repeat-256k-7z-unicode-pw", "repeat-256k", "7z",
            ["--target", "1", "--mtime", "fixed", "--encryption", "aes256"],
            password="密码-corpus-2026", tags=["encryption", "unicode-password"],
            notes=["7z accepts Unicode passwords; ZIP passwords stay printable-ASCII only."],
        ))
    if profile["target_size"]:
        cases.append(cli_case(
            "repeat-256k-zip-targetsize", "repeat-256k", "zip",
            ["--target-size", "1MiB", "--size-tolerance", "0", "--mtime", "fixed"],
            tags=["target-size"],
        ))

    # J. Hand-crafted container pathologies the encoder does not emit itself.
    if profile["crafted"]:
        cases.append({
            "kind": "crafted",
            "id": "crafted-multi-member-gz",
            "fixture": "repeat-256k",
            "format": "gzip",
            "options": [],
            "password": None,
            "tags": ["crafted", "multi-member"],
            "size_model_hint": None,
            "notes": ["Concatenated gzip members (RFC 1952); gzip.decompress merges all members."],
        })
        cases.append({
            "kind": "crafted",
            "id": "crafted-multi-stream-xz",
            "fixture": "repeat-256k",
            "format": "xz",
            "options": [],
            "password": None,
            "tags": ["crafted", "multi-stream"],
            "size_model_hint": None,
            "notes": ["Concatenated independent XZ streams; lzma.decompress handles the concatenation."],
        })

    return cases


# ---------------------------------------------------------------------------
# Decoders
# ---------------------------------------------------------------------------


def tar_members_from_bytes(raw, compression):
    modes = {"gz": "r:gz", "bz2": "r:bz2", "xz": "r:xz", "": "r:"}
    with tarfile.open(fileobj=io.BytesIO(raw), mode=modes[compression]) as archive:
        members = {}
        for member in archive.getmembers():
            if member.isfile():
                handle = archive.extractfile(member)
                if handle is not None:
                    members[member.name] = handle.read()
        return members


def stdlib_decode(fmt, blob):
    """Return (members, decoder_name). Single-stream formats use key ''."""
    if fmt == "gzip":
        return {"": gzip.decompress(blob)}, "python-gzip"
    if fmt == "zlib":
        return {"": zlib.decompress(blob)}, "python-zlib"
    if fmt == "xz":
        return {"": lzma.decompress(blob)}, "python-lzma"
    if fmt == "bz2":
        return {"": bz2.decompress(blob)}, "python-bz2"
    if fmt == "br":
        import brotli

        return {"": brotli.decompress(blob)}, "python-brotli"
    if fmt == "tar.gz":
        return tar_members_from_bytes(blob, "gz"), "python-tarfile+gzip"
    if fmt == "tar.bz2":
        return tar_members_from_bytes(blob, "bz2"), "python-tarfile+bz2"
    if fmt == "tar.xz":
        return tar_members_from_bytes(blob, "xz"), "python-tarfile+lzma"
    if fmt == "tar.zlib":
        return tar_members_from_bytes(zlib.decompress(blob), ""), "python-tarfile+zlib"
    if fmt == "tar.br":
        import brotli

        return tar_members_from_bytes(brotli.decompress(blob), ""), "python-tarfile+brotli"
    if fmt == "zip":
        with zipfile.ZipFile(io.BytesIO(blob)) as archive:
            members = {
                info.filename: archive.read(info.filename)
                for info in archive.infolist()
                if not info.is_dir()
            }
        return members, "python-zipfile"
    raise ValueError(f"no stdlib decoder for {fmt}")


def sevenzip_extract(sevenzip, archive, dest, password, timeout=600):
    argv = [sevenzip, "x", "-y", "-bd", "-bb0", f"-o{dest}", str(archive)]
    if password is not None:
        argv.append(f"-p{password}")
    proc = run_command(argv, timeout=timeout)
    if proc.returncode != 0:
        raise RuntimeError(
            "7z extract failed: " + (proc.stdout + proc.stderr).decode("utf-8", "replace")[-800:]
        )
    members = {}
    for path in sorted(dest.rglob("*")):
        if path.is_file():
            members[posix_rel(path, dest)] = path.read_bytes()
    return members


def sevenzip_list(sevenzip, archive, password=None, timeout=120):
    argv = [sevenzip, "l", "-bd", "-bb0", str(archive)]
    if password is not None:
        argv.append(f"-p{password}")
    proc = run_command(argv, timeout=timeout)
    return proc.returncode, (proc.stdout + proc.stderr).decode("utf-8", "replace")


def compare_members(decoded, expected):
    """Compare decoded bytes against expected {path: bytes}. Returns member records."""
    if "" in decoded:
        if len(expected) != 1:
            raise AssertionError("single-stream decoder returned content for a multi-member fixture")
        path, data = next(iter(expected.items()))
        if decoded[""] != data:
            raise AssertionError(f"single-stream content mismatch for {path}")
        return [{"path": path, "sha256": sha256_bytes(data), "bytes": len(data)}]

    missing = sorted(set(expected) - set(decoded))
    extra = sorted(set(decoded) - set(expected))
    if missing or extra:
        raise AssertionError(f"member set mismatch missing={missing[:5]} extra={extra[:5]}")
    records = []
    for path in sorted(expected):
        if decoded[path] != expected[path]:
            raise AssertionError(f"member content mismatch: {path}")
        records.append({"path": path, "sha256": sha256_bytes(expected[path]),
                        "bytes": len(expected[path])})
    return records


def member_hashes(members):
    return [{"path": path, "sha256": sha256_bytes(data), "bytes": len(data)}
            for path, data in sorted(members.items())]


# ---------------------------------------------------------------------------
# Generation + verification
# ---------------------------------------------------------------------------


def create_cli_archive(exe, spec, input_path, archive_path):
    argv = [
        str(exe), "create", str(input_path), "-o", str(archive_path),
        "--format", spec["format"], "--json", *spec["options"],
    ]
    password = spec.get("password")
    if password is not None:
        argv.append("--password-stdin")
    proc = run_command(
        argv, timeout=600,
        stdin_data=(password + "\n").encode("utf-8") if password is not None else None,
    )
    if proc.returncode != 0:
        detail = proc.stderr.decode("utf-8", "replace").strip()
        try:
            detail = json.loads(detail).get("error", detail)
        except json.JSONDecodeError:
            pass
        raise RuntimeError(f"CLI create failed ({spec['id']}): {detail[-500:]}")
    return json.loads(proc.stdout.decode("utf-8"))


def build_crafted_archive(spec, fixtures_dir, fixture_records, archive_path):
    expected = expected_members(fixtures_dir, spec["fixture"], fixture_records)
    data = next(iter(expected.values()))
    if spec["id"] == "crafted-multi-member-gz":
        chunks = [data[i:i + 4096] for i in range(0, len(data), 4096)]
        archive_path.write_bytes(b"".join(gzip.compress(chunk, mtime=0) for chunk in chunks))
    elif spec["id"] == "crafted-multi-stream-xz":
        chunks = [data[i:i + 8192] for i in range(0, len(data), 8192)]
        archive_path.write_bytes(b"".join(
            lzma.compress(chunk, format=lzma.FORMAT_XZ) for chunk in chunks
        ))
    else:
        raise ValueError(f"unknown crafted case {spec['id']}")


def verify_sample(spec, archive_path, expected, ctx):
    """Return (member_records, decoder_evidence, notes, status, error)."""
    fmt = spec["format"]
    password = spec.get("password")
    sevenzip = ctx["sevenzip"]
    brotli_available = ctx["brotli"] is not None
    evidence = []
    notes = list(spec.get("notes", []))

    # Header encryption needs explicit listing checks before the normal decode.
    if "header-encryption" in spec.get("tags", []):
        if not sevenzip:
            return None, evidence, notes, "skipped", "7-Zip unavailable for header-encryption checks"
        rc, listing = sevenzip_list(sevenzip, archive_path)
        if rc == 0:
            raise AssertionError("header-encrypted archive listed without a password")
        for member_path in expected:
            name = Path(member_path).name
            if name and name in listing:
                raise AssertionError(f"member name leaked without password: {name}")
        rc_wrong, _ = sevenzip_list(sevenzip, archive_path, password="wrong-password")
        if rc_wrong == 0:
            raise AssertionError("wrong password accepted for header-encrypted archive")
        evidence.append({"name": "7z-list-no-password", "version": ctx["sevenzip_version"], "ok": True})

    # Decode.
    if fmt == "7z" or (password is not None and fmt == "zip"):
        if not sevenzip:
            return None, evidence, notes, "skipped", "7-Zip unavailable for this sample"
        with tempfile.TemporaryDirectory(prefix="corpus-7z-") as dest:
            decoded = sevenzip_extract(sevenzip, archive_path, Path(dest), password)
        decoder_name = "7z"
        decoder_version = ctx["sevenzip_version"]
        if fmt == "7z":
            notes.append(f"7-Zip {decoder_version} is the independent decoder (no stdlib 7z reader).")
        else:
            notes.append("Encrypted ZIP decoded with 7-Zip; Python zipfile cannot decrypt WinZip AES.")
    elif fmt in ("br", "tar.br") and not brotli_available:
        return None, evidence, notes, "skipped", "python brotli package unavailable"
    else:
        decoded, decoder_name = stdlib_decode(fmt, archive_path.read_bytes())
        decoder_version = {
            "python-gzip": platform.python_version(),
            "python-zlib": platform.python_version(),
            "python-lzma": platform.python_version(),
            "python-bz2": platform.python_version(),
            "python-brotli": ctx["brotli_version"],
            "python-tarfile+gzip": platform.python_version(),
            "python-tarfile+bz2": platform.python_version(),
            "python-tarfile+lzma": platform.python_version(),
            "python-tarfile+zlib": platform.python_version(),
            "python-tarfile+brotli": ctx["brotli_version"],
            "python-zipfile": platform.python_version(),
        }[decoder_name]
        if fmt in ("br", "tar.br"):
            notes.append("7-Zip 16.02 has no Brotli support; verified with Python brotli.")
        if fmt == "zip" and password is None:
            notes.append("Python zipfile independent decode of unencrypted ZIP.")

    evidence.append({"name": decoder_name, "version": decoder_version, "ok": True})
    members = compare_members(decoded, expected)
    return members, evidence, notes, "verified", None


def size_model_for(spec, archive_bytes, samples_by_id):
    hint = spec.get("size_model_hint")
    if not hint:
        return {"kind": "cli_reported", "archive_bytes": archive_bytes}
    if hint["kind"] == "zip_encryption_delta":
        baseline = samples_by_id.get(f"{spec['fixture']}-zip-t1")
        if baseline is None:
            return {"kind": hint["kind"], "expected_delta": hint["expected_delta"], "matches": None}
        delta = archive_bytes - baseline["archive_bytes"]
        expected = hint["expected_delta"]
        return {
            "kind": hint["kind"],
            "baseline_sample": baseline["id"],
            "delta_bytes": delta,
            "expected_delta": expected,
            "matches": delta == expected,
        }
    if hint["kind"] == "seven_header_overhead":
        baseline = samples_by_id.get(hint["baseline_sample"])
        delta = archive_bytes - baseline["archive_bytes"] if baseline else None
        return {
            "kind": hint["kind"],
            "baseline_sample": hint["baseline_sample"],
            "delta_bytes": delta,
            "formula": hint["formula"],
            "reference": hint["reference"],
        }
    return {"kind": hint["kind"], "archive_bytes": archive_bytes}


def output_directory(path, fresh):
    if path.is_symlink():
        raise SystemExit(f"output directory must not be a symlink: {path}")
    path = path.resolve()
    if path.exists() and not path.is_dir():
        raise SystemExit(f"output path is not a directory: {path}")
    if not fresh and path.exists() and any(path.iterdir()):
        raise SystemExit(f"output directory is not empty: {path} (choose another --out or use --fresh)")
    path.mkdir(parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix="run-", dir=path)) if fresh else path


def generate(args):
    profile = PROFILES[args.profile]
    default_name = "evihcra-cli.exe" if os.name == "nt" else "evihcra-cli"
    default_exe = Path(__file__).resolve().parents[1] / "build" / "baseline" / default_name
    exe = args.exe.resolve() if args.exe is not None else default_exe
    if not exe.is_file():
        raise SystemExit(f"Evihcra CLI not found: {exe} (pass --exe)")
    sevenzip, sevenzip_version = detect_sevenzip(args.sevenzip)
    brotli, brotli_version = detect_brotli()
    cli_version = detect_cli_version(exe)
    exe_sha = sha256_file(exe)
    capabilities = detect_capabilities(exe)

    out_dir = output_directory(args.out, args.fresh)
    samples_dir = out_dir / "samples"
    samples_dir.mkdir()
    fixtures_dir, fixture_records = build_fixtures(out_dir, args.seed, profile)
    cases = build_cases(profile, capabilities)

    ctx = {
        "sevenzip": sevenzip,
        "sevenzip_version": sevenzip_version,
        "brotli": brotli,
        "brotli_version": brotli_version,
    }

    samples = []
    samples_by_id = {}
    for index, spec in enumerate(cases, 1):
        archive_path = samples_dir / f"{spec['id']}.{EXTENSIONS[spec['format']]}"
        record = {
            "id": spec["id"],
            "archive": posix_rel(archive_path, out_dir),
            "format": spec["format"],
            "options": spec["options"],
            "password": spec.get("password"),
            "tags": spec["tags"],
            "source_fixture": spec["fixture"],
            "members": [],
            "archive_bytes": None,
            "archive_sha256": None,
            "cli": {},
            "size_model": None,
            "decoders": [],
            "compatibility_notes": list(spec.get("notes", [])),
            "status": "failed",
            "error": None,
        }
        print(f"[{index}/{len(cases)}] {spec['id']}", flush=True)
        if spec["kind"] == "skip":
            record["archive"] = None
            record["status"] = "skipped"
            record["error"] = spec.get("reason")
            record["compatibility_notes"] = list(spec.get("notes", []))
            print(f"    SKIPPED: {spec.get('reason', '')[:200]}", flush=True)
            samples.append(record)
            samples_by_id[record["id"]] = record
            continue
        try:
            if spec["kind"] == "cli":
                if spec["fixture"] in ("mixed-tree", "many"):
                    input_path = fixtures_dir / spec["fixture"]
                else:
                    fixture_record = next(
                        item for item in fixture_records if item["id"] == spec["fixture"]
                    )
                    input_path = fixtures_dir / fixture_record["path"]
                cli_result = create_cli_archive(exe, spec, input_path, archive_path)
                record["cli"] = {
                    key: cli_result[key]
                    for key in ("archive_bytes", "ratio_percent", "target_bytes", "error_bytes",
                                "header_encryption", "security_warnings")
                    if key in cli_result
                }
            else:
                build_crafted_archive(spec, fixtures_dir, fixture_records, archive_path)

            expected = expected_members(fixtures_dir, spec["fixture"], fixture_records)
            record["archive_bytes"] = archive_path.stat().st_size
            record["archive_sha256"] = sha256_file(archive_path)
            if record["cli"] and record["cli"].get("archive_bytes") != record["archive_bytes"]:
                raise AssertionError("CLI archive size does not match the written file")

            if not args.no_verify:
                members, evidence, notes, status, error = verify_sample(
                    spec, archive_path, expected, ctx
                )
                record["members"] = members if members is not None else member_hashes(expected)
                record["decoders"] = evidence
                record["compatibility_notes"] = notes
                record["status"] = status
                record["error"] = error
            else:
                record["members"] = member_hashes(expected)
                record["status"] = "created"

            record["size_model"] = size_model_for(spec, record["archive_bytes"], samples_by_id)
            if record["size_model"].get("matches") is False:
                raise AssertionError("ZIP encryption overhead differs from the size model")
        except Exception as exc:  # noqa: BLE001 - record per-case failure and continue
            record["status"] = "failed"
            record["error"] = str(exc)[:1000]
            print(f"    FAILED: {record['error'][:200]}", flush=True)

        samples.append(record)
        samples_by_id[record["id"]] = record

    summary = {
        "total": len(samples),
        "verified": sum(item["status"] == "verified" for item in samples),
        "created": sum(item["status"] == "created" for item in samples),
        "skipped": sum(item["status"] == "skipped" for item in samples),
        "failed": sum(item["status"] == "failed" for item in samples),
    }
    manifest = {
        "schema_version": 1,
        "generator": "tools/corpus_gen.py",
        "generator_version": GENERATOR_VERSION,
        "evihcra_version": cli_version,
        "exe_sha256": exe_sha,
        "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "seed": args.seed,
        "profile": args.profile,
        "decoders": {
            "python": platform.python_version(),
            "sevenzip": sevenzip_version,
            "brotli": brotli_version,
        },
        "capabilities": capabilities,
        "fixtures": fixture_records,
        "samples": samples,
        "summary": summary,
    }
    manifest_path = out_dir / "manifest.json"
    tmp_path = manifest_path.with_suffix(".json.tmp")
    tmp_path.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    tmp_path.replace(manifest_path)

    print("\n=== corpus summary ===")
    print(json.dumps(summary, ensure_ascii=False))
    print(f"manifest: {manifest_path}")
    if summary["failed"]:
        print("failed samples:", [item["id"] for item in samples if item["status"] == "failed"])
        return 1
    return 0


def check_corpus(out_dir, sevenzip_path=None):
    manifest_path = out_dir / "manifest.json"
    if not manifest_path.exists():
        raise SystemExit(f"no manifest.json under {out_dir}")
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    fixtures_dir = out_dir / "fixtures"
    sevenzip, sevenzip_version = detect_sevenzip(sevenzip_path)
    brotli, brotli_version = detect_brotli()
    ctx = {
        "sevenzip": sevenzip,
        "sevenzip_version": sevenzip_version,
        "brotli": brotli,
        "brotli_version": brotli_version,
    }
    failures = []
    incomplete = []
    verified = 0
    capability_skips = 0
    for fixture in manifest.get("fixtures", []):
        if fixture.get("kind") != "file" or not fixture.get("sha256"):
            continue
        fixture_path = fixtures_dir / fixture["path"]
        if not fixture_path.exists() or sha256_file(fixture_path) != fixture["sha256"]:
            failures.append((fixture["id"], "fixture missing or sha256 changed"))
    for record in manifest["samples"]:
        status = record.get("status")
        if status == "skipped" and record.get("archive") is None:
            capability_skips += 1
            continue
        if status not in ("verified", "created", "skipped"):
            failures.append((record["id"], record.get("error") or f"invalid record status: {status}"))
            continue
        spec = {
            "id": record["id"],
            "format": record["format"],
            "options": record["options"],
            "password": record.get("password"),
            "tags": record["tags"],
            "notes": record.get("compatibility_notes", []),
            "fixture": record["source_fixture"],
        }
        try:
            archive_path = (out_dir / record["archive"]).resolve()
            if not archive_path.is_relative_to(out_dir / "samples") or not archive_path.is_file():
                raise ValueError("archive missing or outside the samples directory")
            if sha256_file(archive_path) != record["archive_sha256"]:
                raise ValueError("archive sha256 changed")
            expected = expected_members(fixtures_dir, spec["fixture"], manifest["fixtures"])
            members, _, _, status, error = verify_sample(spec, archive_path, expected, ctx)
            if status == "skipped":
                incomplete.append((record["id"], error))
                continue
            if status != "verified" or members is None:
                raise ValueError(error or "independent decoding did not complete")
            recorded = sorted(record["members"], key=lambda item: item["path"])
            if recorded != members:
                raise ValueError("member hashes or sizes differ from manifest")
            verified += 1
        except Exception as exc:  # noqa: BLE001
            failures.append((record["id"], str(exc)[:300]))

    print(f"verification: {verified} verified, {capability_skips} unavailable at generation, "
          f"{len(incomplete)} incomplete, {len(failures)} failure(s)")
    for sample_id, reason in incomplete:
        print(f"  INCOMPLETE {sample_id}: {reason}")
    for sample_id, reason in failures:
        print(f"  FAIL {sample_id}: {reason}")
    return 1 if failures or incomplete or not verified else 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__,
                                   formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--exe", type=Path, help="path to evihcra-cli (default build/baseline)")
    parser.add_argument("--sevenzip", type=Path, help="path to 7z binary (default PATH or /usr/bin/7z)")
    parser.add_argument("--out", type=Path, default=Path("build/corpus"),
                        help="output directory (must be empty for generation)")
    parser.add_argument("--profile", choices=sorted(PROFILES), default="standard")
    parser.add_argument("--seed", type=int, default=SEED_DEFAULT)
    parser.add_argument("--no-verify", action="store_true", help="create archives without decoding")
    parser.add_argument("--fresh", action="store_true", help="create a new run directory under --out")
    parser.add_argument("--check", type=Path, metavar="DIR",
                        help="re-verify an existing corpus directory against its manifest")
    args = parser.parse_args(argv)

    if args.check:
        return check_corpus(args.check.resolve(), args.sevenzip)
    return generate(args)


if __name__ == "__main__":
    raise SystemExit(main())
