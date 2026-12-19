"""Create and inspect the first-install 23G90 Data seed on a macOS runner."""

from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import plistlib
import subprocess
import sys
import tempfile
import tomllib
from types import SimpleNamespace
import uuid


ROOT = Path(__file__).resolve().parents[1]
UNIXNU = ROOT / "UniXNU"
PROFILE = ROOT / "profiles/os/ios-26.6.2-23G90-iphone18_3/profile.toml"
IPSW_SHA256 = "df5557bbfb2461e77b85dc7bef660af40e431d27e9750087850852d6890e8a3a"
LOGICAL_BYTES = 4 * 1024**3


def digest(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


@contextmanager
def attached(image, *options):
    result = subprocess.check_output(["hdiutil", "attach", "-readonly", "-nobrowse", "-plist", *options, str(image)])
    entities = plistlib.loads(result)["system-entities"]
    devices = [entry["dev-entry"] for entry in entities if "dev-entry" in entry]
    if not devices:
        raise RuntimeError("hdiutil returned no disk device")
    try:
        yield entities, devices
    finally:
        subprocess.run(["hdiutil", "detach", devices[0]], check=True)


def prepare_generator():
    # The pinned grow step reattaches a raw image and cannot identify its
    # APFS container on macos-26. Create the installation at its final size.
    generator = UNIXNU / "scripts/make-data-seed.py"
    source = generator.read_text(encoding="utf-8")
    edits = (
        ("'-size', '32m'", "'-size', f'{args.gib}g'"),
        (
            "        finally:\n            subprocess.run(['hdiutil', 'detach', device], check=True)",
            "            info = plistlib.loads(subprocess.check_output(['diskutil', 'info', '-plist', mount]))\n"
            "            if info.get('VolumeName') != 'Data' or not info.get('VolumeUUID'):\n"
            "                raise RuntimeError('mounted APFS seed has no Data volume identity')\n"
            "            args.output.with_suffix('.uuid').write_text(info['VolumeUUID'], encoding='ascii')\n"
            "        finally:\n            subprocess.run(['hdiutil', 'detach', device], check=True)",
        ),
        (
            "        base = work / 'base.dbr'\n"
            "        packed_ramdisk.pack(raw, base)\n"
            "        candidate = work / 'data.dbr'\n"
            "        subprocess.run([sys.executable, ROOT / 'scripts/seed-data-grow.py', '--gib', str(args.gib), base, candidate], check=True)\n"
            "        candidate.replace(args.output)",
            "        if raw.stat().st_size != args.gib * 1024**3:\n"
            "            raise RuntimeError('APFS image size differs from the requested size')\n"
            "        packed_ramdisk.pack(raw, args.output)",
        ),
    )
    for original, replacement in edits:
        if source.count(original) != 1:
            raise RuntimeError("the pinned seed generator differs from the reviewed source")
        source = source.replace(original, replacement)
    compile(source, str(generator), "exec")
    generator.write_text(source, encoding="utf-8")
    return generator


def main():
    sys.path[:0] = [str(UNIXNU / "scripts"), str(UNIXNU / "drivers/DarwinBoot/Test")]
    import packed_ramdisk
    from unixnu.ipsw import Ipsw

    profile = tomllib.loads(PROFILE.read_text(encoding="utf-8"))
    output = ROOT / "data-seed"
    output.mkdir(exist_ok=False)
    seed = output / "data.dbr"
    generator = prepare_generator()
    with tempfile.TemporaryDirectory(prefix="k70-23g90-", dir=os.environ["RUNNER_TEMP"]) as tmp:
        work = Path(tmp)
        ipsw = work / "donor.ipsw"
        subprocess.run(["curl", "--fail", "--location", "--retry", "3", "--output", str(ipsw),
                        profile["ipsw"]["url"]], check=True)
        if digest(ipsw) != IPSW_SHA256:
            raise RuntimeError("donor IPSW SHA-256 mismatch")
        source = Ipsw(SimpleNamespace(board=profile, out_root=work), spec=str(ipsw))
        try:
            os_image = source.disk_image("OS")
            wrapped = source.cache / source.member("OS")
        finally:
            source.zip.close()
            source.stream.close()
        if digest(os_image) != profile["root"]["os_image_sha256"]:
            raise RuntimeError("23G90 OS disk image SHA-256 mismatch")
        ipsw.unlink()
        if wrapped != os_image:
            wrapped.unlink()
        with attached(os_image) as (entities, _):
            mounts = [
                Path(entry["mount-point"]) for entry in entities
                if "mount-point" in entry and (Path(entry["mount-point"]) / "sbin/launchd").is_file()
            ]
            if len(mounts) != 1:
                raise RuntimeError(f"expected one 23G90 OS mount, found {len(mounts)}")
            subprocess.run([sys.executable, str(generator),
                            str(mounts[0]), str(seed), "--gib", "4", "--build", "23G90", "--skip-setup"],
                           cwd=UNIXNU, check=True)
        os_image.unlink()
        logical, _ = packed_ramdisk.regions(seed.read_bytes())
        if logical != LOGICAL_BYTES:
            raise RuntimeError("Data seed does not describe a 4 GiB disk")
        identity = seed.with_suffix(".uuid")
        volume_uuid = str(uuid.UUID(identity.read_text(encoding="ascii").strip())).upper()
        identity.unlink()
        report = {"build": "23G90", "format": "DBRDISK1", "logical_bytes": logical,
                  "packed_bytes": seed.stat().st_size, "data_volume_uuid": volume_uuid,
                  "sha256": digest(seed)}
        encoded = json.dumps(report, indent=2) + "\n"
        (output / "data.json").write_text(encoded, encoding="utf-8")
        print(encoded, end="")


if __name__ == "__main__":
    main()
