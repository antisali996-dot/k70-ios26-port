# Milestones

Each stage records what broke and what the actual root cause was. The root cause
matters more than the fix: several early attempts changed the wrong thing because
the symptom pointed elsewhere.

Official stages follow the project outline (M1–M18); the mapping here is
M1≈Stage 1–2, M2≈Stage 3–4, M3–M5≈Stage 5, M6≈Stage 7.

---

## M1 — UEFI hand-off and kernel load

**Goal.** Get the firmware to hand control to the self-built kernel.

**What broke.**

`Synchronous Exception @0xC6929FD8` right at entry. The address is inside the
firmware, not the kernel, which is what made it confusing.

**Root cause.** Two historical `fixmem` entries were missing from the firmware
volume build, so memory that the platform expects reserved was handed out as
normal RAM.

**Fix.** Restore both entries. The exception disappears.

**Second break.** `BRK #0xbffc`. Converting the kernel cache to `MH_EXECUTE`
destroyed the collection header — `arm_init.c:254` asserts
`kc_mh->filetype == MH_FILESET`, and that assert fired.

**Fix.** Keep the image as the original `MH_FILESET`. Do not convert.

**Outcome.** `arm_init` → `arm_vm_init` → `Darwin Kernel Version 25.5.0` →
`vm_mem_bootstrap`.

---

## M2 — Kernel startup

**Goal.** Get from page-table setup to a running BSD layer.

### Break 1: `pmap_map_bd @pmap.c:2001`

**What it looked like.** A mapping-table overflow, suggesting the framebuffer
budget was miscalculated.

**Root cause.** The observation backend mapped the framebuffer a second time
after `arm_vm_init`. `arm_vm_init` pre-builds exactly one L3 table for the
framebuffer; two mappings exceed it.

**Fix.** Make the observer passive. Defer rendering until the native bind.

### Break 2: `Unaligned kernel` at `___bzero+0x48`

**What it looked like.** A compiler or alignment bug.

**Root cause.** `bzero` uses `DC ZVA`, which is illegal on a Write-Combine DMA
buffer. ShengUfs cleared its contiguous host buffer that way.

**Fix.** Clear those buffers byte-wise through `volatile` in ShengUfs
(`hostContiguous`, two sites).

### Break 3: root manifest rejected

**What it looked like.** A signature or policy failure during mount.

**Root cause.** The `unixnu` container held iOS 16 content: big-endian byte
order, a SystemOS window smaller than the signed size, and stale hashes.

**Fix.** Rebuild a correct `SHNGROOT` v2 container from the 23G90 DMGs
(see `m4-root/`), then write it in chunks and verify by read-back.

---

## M3–M4 — Root container

**Goal.** A container whose contents match what the profile signs.

The container stores block hashes for the OS and SystemOS APFS images; the signed
policy bundle pins both the image digests and the hash-table digests. Building it
means reading the two DMGs, hashing every 4 KiB block, and laying the tables out
exactly as the header describes.

`m4-root/build_candidate.py` does this on the host — no device involved. It
verifies the policy bundle digest, both image digests, the volume UUIDs, and the
final container header before writing anything.

Writing is separate (`write_chunked.sh`) so the container can be inspected first.

---

## M5a/M5b — Mount and root authentication

### Break: `Gate used is invalid`

**What it looked like.** A locking bug in the kernel.

**Root cause.** Reference-order matching bound the donor's two-argument
`lck_rw_gate_close` to the native single-argument `gate_close`. An rw-lock was
being closed as if it were a gate.

**Fix.** Add a reviewed mapping for that site. After it, `bsd_init: done`, the
root mounts (M5a) and root authentication passes (M5b).

---

## M6 — launchd

### Gate 1: code signature

**What it looked like.** AMFI rejecting launchd.

**Root cause.** The payload carried no trust cache, so the ad-hoc signature could
not be validated.

**Fix.** Build and pass `--trust-cache`. The signature check then reports
accepted.

### Gate 2: `unable to query trust cache: invalid query type: 3`

**Root cause.** The native build's query-type ceiling rejected type 3, which the
23G90 donor supports.

**Fix.** Narrow the gate to allow exactly that type. This is not the launchd
blocker, but it removes a false failure.

### Current blocker: Image4 ignition

See `STATUS.md`. The kernel reaches the launchd exec signature check and passes
it, then PID1 blocks on the `ignition_blob` gate because Image4 waits without a
timeout for an `IOAESAccelerator` that this SoC does not have.

---

## Lessons that shaped the work

- **A symptom's location is not the fault's location.** The firmware exception
  came from a missing reservation; the unaligned kernel came from a DMA-buffer
  clear; the gate panic came from a binding mismatch.
- **Reference-order matching is a guess until it is checked.** It bound the wrong
  function once and that cost a full stage.
- **The display shows the last 40 lines.** A number on screen is the last line
  written, not the last line that fits.
- **Non-determinism is real here.** The same image reaches different checkpoints
  on different runs; judge by the furthest one and by whether ignition appears.
