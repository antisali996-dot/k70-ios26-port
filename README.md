# vermeer — Redmi K70 (SM8550) iOS 26.6.2

Self-built ARM64e XNU running iOS 26.6.2 (23G90) userland on the Xiaomi Redmi K70
(`vermeer`, Qualcomm SM8550).

[中文](docs/zh.md) · [Status](docs/STATUS.md) · [Build](docs/build.md) ·
[Milestones](docs/milestones.md) · [References](docs/references.md)

## What this is

| | |
|---|---|
| Device | Redmi K70 / `vermeer` / SM8550 |
| Donor | iOS 26.6.2, build `23G90`, `iPhone18,3` |
| XNU | `12377.121.6` (Darwin `25.5.0`), pin `18ff86af` |
| Arch | ARM64e |

The kernel builds from source and prelinks against the 23G90 kernel cache. This
SoC has no Apple TXM/PPL, so the build uses the NONE software backend throughout.

This repository is also the board repository: `board.toml` sits at the root.
Large inputs (IPSW, DMGs, kernels, images) are never committed — the recipes take
a path and verify a digest.

## Status

The kernel completes `bsd_init`, mounts the root, passes root authentication and
reaches launchd's exec signature check, which passes:

```
PROC: 1 launchd exec process signature accepted
EXIT: 1 init rv=0 ns=0 code=0
```

PID1 then blocks: Image4 ignition waits without a timeout for an
`IOAESAccelerator` service that this SoC does not have, so the `ignition_blob`
gate is never released. Details in [`docs/STATUS.md`](docs/STATUS.md).

## Tree

```
board.toml              board description
configs/                vermeer_defconfig
dts/                    hardware device tree
feeds.toml              pinned upstream sources
porting.toml            porting record
unixnu.lock             resolved source commits

drivers/ShengUfs/       UFS driver and source-storage adapter
package/                source-storage runtime and boot helpers
firmware/dtb/           the device tree the board carries
scripts/                build helpers and policy staging

patches/                grouped by what they modify
  upstream/               UniXNU tooling
  xnu/                    device-side XNU series
  provider/               software AES provider
  bindings/               rebuilt IOAESAccelerator table
extra-patches/          observation overlays

profiles/os/            23G90 OS profile
m4-root/                root container recipe
docs/                   status, build, milestones, references, reports
.github/workflows/      policy generation and kernel build
```

## Inputs

1. `iPhone18,3_26.6.2_23G90_Restore.ipsw` from Apple's CDN; extract `os.dmg` and
   `systemos.dmg`.
2. A UniXNU checkout at pin `18ff86af`.
3. Owner policies for the trust cache and root authentication — derived from the
   IPSW by `scripts/make-root-policies.py`.

Every input is checked by SHA-256 before use.

## Build

```sh
./unixnu defconfig vermeer_defconfig -D ../UniXNU-vermeer --os ios-26.6.2-23G90-iphone18_3
./unixnu tree        -D ../UniXNU-vermeer --os ios-26.6.2-23G90-iphone18_3
./unixnu build kernel -D ../UniXNU-vermeer --os ios-26.6.2-23G90-iphone18_3
```

Root container, payload and boot image: [`docs/build.md`](docs/build.md).

## Boot

Temporary only — no partition is written:

```sh
fastboot boot boot.img
```

The screen shows numbered checkpoints and, at the bottom, the last stage marker
plus the launchd process lines. Blue `PROC:` / `EXIT:` means the exec signature
was accepted. Those lines are intermittent on the same image; judge a run by the
highest checkpoint reached and by whether `Darwin Ignition Sequence` appears.

## Rules

Do not flash. Do not relax a verification check to make a build pass. Every claim
comes from a log line, a hexdump or a measured digest. Change one variable at a
time. See [`AGENTS.md`](AGENTS.md).
