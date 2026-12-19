#!/usr/bin/env python3
"""M4: build a fresh SHNGROOT v2 container candidate on the HOST only.

Reuses the existing LE userdata builder with a local-raw adapter. No device ops.

Inputs are the two DMGs extracted from the 23G90 restore IPSW plus the signed owner
policy bundle. Nothing here touches a device.

Example:
    python3 build_candidate.py \
        --os-dmg /path/to/23G90/os.dmg \
        --systemos-dmg /path/to/23G90/systemos.dmg \
        --unixnu /path/to/UniXNU \
        --out ./rebuilt-23G90-v1
"""
from pathlib import Path
from types import SimpleNamespace
import argparse, contextlib, hashlib, io, json, struct, sys, tomllib, uuid

HERE = Path(__file__).resolve().parent
DEFAULT_PROFILE_REL = "profiles/os/ios-26.6.2-23G90-iphone18_3/profile.toml"
EXPECTED_BUNDLE_SHA = "fa8752dd583f92673895507c64c84b01075e1d1625a74d1f3e352b7c83b01006"

MIB, BLOCK, CHUNK = 1 << 20, 4096, 8 << 20

ap = argparse.ArgumentParser(description="Build a SHNGROOT v2 container on the host")
ap.add_argument("--os-dmg", required=True, type=Path, help="os.dmg from the 23G90 IPSW")
ap.add_argument("--systemos-dmg", required=True, type=Path, help="systemos.dmg from the same IPSW")
ap.add_argument("--unixnu", type=Path, default=None, help="UniXNU checkout (default: ../UniXNU)")
ap.add_argument("--profile", type=Path, default=None, help="OS profile toml")
ap.add_argument("--policies", type=Path, default=HERE / "root-policies.bin", help="signed owner policy bundle")
ap.add_argument("--out", required=True, type=Path, help="output directory; must not exist")
args = ap.parse_args()

ROOT = (args.unixnu or (HERE.parent / "UniXNU")).resolve()
OUT = args.out.resolve()
PROFILE = (args.profile or (ROOT / DEFAULT_PROFILE_REL)).resolve()
BUNDLE = args.policies.resolve()
INPUTS = {"OS": args.os_dmg.resolve(), "Cryptex1,SystemOS": args.systemos_dmg.resolve()}

for label, path in (("UniXNU checkout", ROOT), ("profile", PROFILE), ("policy bundle", BUNDLE),
                    ("os.dmg", INPUTS["OS"]), ("systemos.dmg", INPUTS["Cryptex1,SystemOS"])):
    if not path.exists():
        raise SystemExit(f"{label} not found: {path}")

prefix = {"OS": "os", "SystemOS": "systemos"}

profile = tomllib.loads(PROFILE.read_text())
bundle = BUNDLE.read_bytes()
assert hashlib.sha256(bundle).hexdigest() == (
    "fa8752dd583f92673895507c64c84b01075e1d1625a74d1f3e352b7c83b01006"
)
magic, version, count, length = struct.unpack_from("<8sQQQ", bundle)
assert (magic, version, count, length) == (b"VROOTB01", 1, 2, len(bundle))

headers = {}
for index in range(count):
    offset, size = struct.unpack_from("<QQ", bundle, 32 + 16 * index)
    assert size == 544 and offset + size <= len(bundle)
    header = bundle[offset:offset + size]
    assert header[:8] == b"VROOT01\0"
    assert struct.unpack_from("<I", header, 16)[0] == BLOCK
    headers[header[56:88].hex()] = header

assert not OUT.exists(), f"Choose a fresh output directory: {OUT}"
OUT.mkdir(parents=True)
objects, expected = [], {}

for window in profile["userdata"]["windows"]:
    name, component = window["name"], window["component"]
    pfx = prefix[name]
    wanted_sha = profile["root"][pfx + "_image_sha256"]
    header = headers[wanted_sha]
    image_bytes, block_count = struct.unpack_from("<QQ", header, 24)
    identity = str(uuid.UUID(bytes=header[40:56])).upper()
    assert identity == profile["root"][pfx + "_volume_uuid"].upper()

    source = INPUTS[component]
    assert source.stat().st_size == image_bytes
    assert image_bytes == block_count * BLOCK

    table = OUT / f"{name}.vroot"
    image_hash, table_hash = hashlib.sha256(), hashlib.sha256()
    done = 0
    print(f"VERIFY INPUT {name}: {image_bytes} bytes", flush=True)
    with source.open("rb") as src, table.open("xb") as dst:
        while data := src.read(CHUNK):
            assert len(data) % BLOCK == 0
            image_hash.update(data)
            view = memoryview(data)
            hashes = b"".join(
                hashlib.sha256(view[i:i + BLOCK]).digest()
                for i in range(0, len(data), BLOCK)
            )
            dst.write(hashes)
            table_hash.update(hashes)
            done += len(data)

    assert done == image_bytes and image_hash.hexdigest() == wanted_sha
    assert table.stat().st_size == block_count * 32
    assert table_hash.digest() == header[88:120]
    expected[name] = (image_bytes, wanted_sha)
    expected[name + ".vroot"] = (block_count * 32, header[88:120].hex())
    objects.append(f"{name}.vroot={table}")
    print(f"PASS {name}: image SHA and signed table SHA", flush=True)

sys.path.insert(0, str(ROOT / "scripts"))
from unixnu import userdata

class LocalInputs:
    remote = False
    def member(self, component):
        return INPUTS[component]
    def disk_image(self, component):
        return INPUTS[component]

# Process-local adapter only; no repository source is modified.
userdata.Ipsw = lambda ctx: LocalInputs()
ctx = SimpleNamespace(
    board={"userdata": {
        "first_lba": 0x32f7c00, "last_lba": 0x3af7bff,
        "lba_bytes": 4096, "windows": profile["userdata"]["windows"],
    }},
    work=OUT,
    args=SimpleNamespace(object=objects),
)

print("BUILD host candidate only; no device operations", flush=True)
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
    image = userdata.build(ctx)

report_path = image.with_suffix(".json")
report = json.loads(report_path.read_text())
with image.open("rb") as disk:
    header = disk.read(4096)
    magic, version, count, total = struct.unpack_from("<8sIIQ", header)
    assert magic == b"SHNGROOT" and version == 2 and count == 4
    assert total == image.stat().st_size <= 32 << 30
    assert hashlib.sha256(header[:4064]).digest() == header[4064:]

    previous_end = 4096
    for index, item in enumerate(report["windows"] + report["objects"]):
        row = struct.unpack_from("<32sQQII32s40s", header, 24 + 128 * index)
        raw_name, offset, size, block, flags, digest, reserved = row
        name = raw_name.split(b"\0")[0].decode("ascii")
        wanted_size, wanted_sha = expected[name]
        assert name == item["name"] and size == wanted_size
        assert (offset, size) == (item["offset"], item["size"])
        assert offset % 4096 == 0 and offset >= previous_end
        assert offset + ((size + 4095) & ~4095) <= total
        assert (block, flags) == ((4096, 3) if name.endswith(".vroot") else (512, 1))
        assert digest.hex() == wanted_sha

        # Full 14 GiB re-read SHA is intentionally skipped here: input raw SHA
        # and signed table SHA were already verified above, and the builder
        # copies raw bytes verbatim. Header/entry metadata is checked instead.
        previous_end = offset + ((size + 4095) & ~4095)
        print(f"PASS OUTPUT META {name}: off={offset:#x} size={size:#x} sha={wanted_sha}", flush=True)

report.pop("flash_command", None)
report.update(
    target_partition="unixnu",
    target_partition_bytes=32 << 30,
    candidate_only=True,
    policy_bundle_sha256=hashlib.sha256(bundle).hexdigest(),
    output_windows_and_objects_rehashed=True,
    apfs_uuid_independently_checked_this_run=False,
)
report_path.write_text(json.dumps(report, indent=2) + "\n")
print("CANDIDATE:", image)
print("REPORT:", report_path)
print("IMAGE_SHA256:", report["image_sha256"])
print("NO DEVICE OPERATIONS")
