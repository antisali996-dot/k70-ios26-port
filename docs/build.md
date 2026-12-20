# Build guide

Everything below runs on the host. Nothing here writes to the device; flashing is
a separate decision and is always `fastboot boot`.

## 1. Inputs

| Input | Where it comes from | Checked by |
|---|---|---|
| `iPhone18,3_26.6.2_23G90_Restore.ipsw` | Apple CDN, URL in the OS profile | profile pins |
| `os.dmg`, `systemos.dmg` | extracted from that IPSW | signed image digests |
| UniXNU checkout | pin `18ff86afcb26764c80d18e76bc3189da05a18371` | commit id |
| board repository | pin `2b350fb0ed773978e59f5fceb595ca0edf93648a` | commit id |
| owner policy bundle | `m4-root/root-policies.bin` (in this repo) | `fa8752dd…` |
| trust cache bundle | built from the profile's trust-cache inputs | `a3cfc8bb…` |

Extract the DMGs from the IPSW once; they are 9.1 GB and 5.0 GB and are not
stored anywhere in this repository.

## 2. Apply the patch set

The kernel patches apply to the UniXNU checkout; the provider observation patches
apply to its `SoftwareAES` and `build-arm-driver.py`.

```sh
# from the UniXNU checkout
git apply /path/to/patches/provider/source-nativeaes.patch
git apply /path/to/patches/provider/integrity-contract.patch

# provider object
( cd drivers/SoftwareAES && git apply /path/to/patches/provider/nativeaes-obs.patch )

# build helper
git apply /path/to/patches/provider/armdriver-obs.patch
```

`prelink-abs-fix.patch` touches `kits/XnuPrelink/fileset_layout.py`:

```sh
( cd kits/XnuPrelink && git apply /path/to/patches/provider/prelink-abs-fix.patch )
```

It is documented but currently **not** applied — measurements showed it does not
change the outcome (see `STATUS.md`).

## 3. Select the board and assemble the tree

```sh
./unixnu defconfig vermeer_defconfig -D ../UniXNU-vermeer --os ios-26.6.2-23G90-iphone18_3
./unixnu tree                        -D ../UniXNU-vermeer --os ios-26.6.2-23G90-iphone18_3
```

The assembled tree lives under
`out/vermeer/ios-26.6.2-23G90-iphone18_3/vermeer/tree`.

## 4. Place the owner policies

`build-arm-driver.py` runs from the assembled tree, so its root is the tree, not
the checkout. Copy the policies where the storage archive builder reads them:

```sh
TREE=$(ls -d out/vermeer/*/vermeer/tree | head -1)
DEST="$TREE/build/verified-root-23G90"
mkdir -p "$DEST"
cp -R policies-ready/OS policies-ready/SystemOS "$DEST/"
```

All three files must be present in each window: `manifest.header.bin`,
`trusted-key.bin`, `verification.json`.

## 5. Build the kernel

```sh
./unixnu build kernel -D ../UniXNU-vermeer --os ios-26.6.2-23G90-iphone18_3
```

This runs a bootstrap pass (link failure there is expected and tolerated — it only
has to leave compile records), then builds the archive recipes, then the final
link and prelink.

Output: `out/vermeer/<profile>/vermeer/kernel/kernel.macho` plus `kernel.json`.

`kernel.json` reports `mapping_complete`, `missing`, `stubbed`, the collection
slide, and the per-segment old→new layout. `missing` and `stubbed` must be empty.

On a local build, run `scripts/patch-amfi-23g90-split.py` after the kernel build with
`--require-site-rebound` and `--native-nm` from `xcrun nm -gU` on the native kernel
named in `kernel.json` (checked against `inputs.native_sha256`). It writes patched
`kernel.macho`, `kernel.json`, and `kernel.patch-evidence.json`; copy the first two back
over the output directory. The CI workflow runs the same post-prelink compensation: it
changes only the AMFI `vnode_check_signature` free-length reader at donor
`0xfffffe0008f05da4` to `mov w9, #12`, so the GOT rebind to `_unixnu_kernel_stack_shift`
(15) does not turn that second reader into 32 KiB rounding.

## 6. Root container (M3–M4)

```sh
python3 m4-root/build_candidate.py \
    --os-dmg       /path/to/23G90/os.dmg \
    --systemos-dmg /path/to/23G90/systemos.dmg \
    --unixnu       /path/to/UniXNU \
    --out          ./rebuilt-23G90-v1
```

It verifies, in order: the policy bundle digest, both image digests against the
signed headers, the volume UUIDs against the profile, and each block-hash table
against its signed digest. A mismatch stops it before anything is written.

Writing to the `unixnu` partition is a separate, deliberate step
(`m4-root/write_chunked.sh`) with read-back verification.

## 7. Payload and boot image

```sh
./unixnu build payload -D ../UniXNU-vermeer --os ios-26.6.2-23G90-iphone18_3 \
    --unique-chip-id <chip-id> \
    --trust-cache <trust-cache-bundle>

./unixnu bootimg -D ../UniXNU-vermeer --os ios-26.6.2-23G90-iphone18_3
```

`--unique-chip-id` is the platform seed written into the ADT. It must be the
device's value; a placeholder produces an image that cannot boot. The chip id
comes from the ADT of a known-good payload if you have one.

The payload volume layout matters: the FAT volume is preceded by a 4 KiB page
(the device-tree string table). Replacing the payload means preserving that page.

## 8. Boot

```sh
fastboot boot boot.img
```

Temporary. No partition is written. `current-slot`, `product` and the partitions
are unchanged afterwards.

## 9. Reading the screen

The display shows:

- a header with `STG` / `VM` / `IRQ` / `FAULT` / `BRK` counters and
  `CLOCK_CREATED`
- the last 40 log lines, each prefixed by its sequence number
- a green `LAST:` line
- blue `PROC:` / `EXIT:` lines when launchd's exec signature is accepted

The sequence number is the last line written. A truncated line means the line was
longer than 79 columns, not that output was lost.

## 10. Verifying a build

Things worth checking before any device run:

- `kernel.json`: `mapping_complete` true, `missing` and `stubbed` empty.
- The image is `MH_FILESET` (filetype 12), not `MH_KEXT_BUNDLE`.
- Every absolute binding lands inside a segment of the produced kernel.
- The payload volume still starts with the 4 KiB device-tree page followed by the
  FAT volume.
- `payload.json` and `boot.json` record the kernel digest you expect.
