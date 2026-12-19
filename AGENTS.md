# AGENTS.md

Notes for anyone — human or automated — working on this repository.

## What this repository is

Device-side inputs for a self-built XNU running on the Redmi K70 (`vermeer`,
SM8550), pointed at an iOS 26.6.2 / 23G90 donor. It carries board
configuration, a patch set, and build recipes. It is **not** a fork of UniXNU
and does not vendor Apple binaries.

## Hard rules

1. **Never flash.** Bring-up boots are `fastboot boot <image>`, which loads the
   image into memory. Do not write `boot`, `system`, `vendor` or any other
   partition as part of ordinary work.
2. **Never commit large inputs.** IPSW, DMGs, built kernels and images stay out
   of the tree. If a recipe needs one, it takes a path and verifies the digest.
3. **Do not relax verification to make something build.** No `--allow-missing`,
   no deleting kexts, no empty stubs, no skipping a hash check, no editing an
   expected digest.
4. **Every claim comes from bytes.** A log line, a hexdump, a source line, a
   measured digest. Not from "it looks like" or "the name is similar".
5. **Change one variable at a time.** Builds that move several things at once
   cannot be interpreted, and this bring-up has already lost time to that.

## How to test a change

The device is the only oracle. Before spending a run:

- `kernel.json` must report `mapping_complete: true` with `missing` and
  `stubbed` both empty.
- The produced image must be `MH_FILESET` (filetype 12).
- Every absolute binding must land inside a segment of the produced kernel.
- The payload volume must keep its leading 4 KiB device-tree page ahead of the
  FAT volume.

Then boot once and read the checkpoint number, not the text of the last line:
the display is a 40-line ring buffer with 79 columns, so long lines are
truncated and the sequence number is the reliable signal.

## Interpreting a run

- The good baseline reaches `SN2 END` around checkpoint 400 and prints
  `PROC:` / `EXIT:` in blue.
- Those blue lines are **intermittent** on the same image. A run without them is
  not automatically a regression.
- Judge by the highest checkpoint reached and by whether `Darwin Ignition
  Sequence` appears.

## Patches

Apply order matters. `docs/build.md` lists it. Two of the patches touch
submodules (`drivers/SoftwareAES`, `kits/XnuPrelink`) and must be applied from
inside those checkouts.

`prelink-abs-fix.patch` is kept for the record but is **not** applied: a
controlled run showed it does not change the outcome.

## Documentation

- `docs/STATUS.md` — where the bring-up stands and what blocks it
- `docs/milestones.md` — what each stage broke on, and the real cause
- `docs/build.md` — the build and boot procedure

Keep these current. A claim that is not reproducible from the tree is not a
result.
