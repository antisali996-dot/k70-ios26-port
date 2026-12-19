# References

What this tree is built from, what it was measured against, and what it is not.

## Pinned upstream

These are fetched by `unixnu fetch` and recorded in `unixnu.lock`. Nothing here is
vendored; the pins are what makes a build reproducible.

| Source | Where | Why this one |
|---|---|---|
| `UniXNU` | `github.com/UniXNU/UniXNU` @ `18ff86af` | the base tree: build steps, prelink kit, XNU recipe |
| `UniXNU-sm8550-common` | `github.com/UniXNU/UniXNU-sm8550-common` @ `a9f45dc6` | SM8550 SoC support; same pin the reference SM8550 board uses |
| `ShengUfs` | pinned @ `bf217394` | fork of the catalog component; see below |
| `SoftwareAES` | `github.com/UniXNU/SoftwareAES` @ `4a45326d` | the software `IOAESAccelerator` provider |
| `corecrypto-2023` | pinned @ `11fba65b` | the source crypto provider `CRYPTO_BOOTSTRAP=source` links |
| `AvailabilityVersions`, `IOHIDFamily`, `IOStorageFamily`, `libplatform` | see `unixnu.lock` | Apple open-source pieces the kernel recipe needs |

### Why ShengUfs is a fork

Upstream `ShengUfs` hardcodes the GPT partition name that carries the root image
(`userdata`). On the reference board the root image was flashed over the whole
`userdata` partition; here Android's `userdata` stays intact and the root image
lives in its own partition. The fork turns that name into a boot argument whose
default is still `userdata`, so behaviour is identical when the argument is
absent. It does nothing else. It is pinned because the driver owns DMA, SMMU and
the command ring — a moving target there would make a failed boot impossible to
attribute.

## Donor

| | |
|---|---|
| IPSW | `iPhone18,3_26.6.2_23G90_Restore.ipsw`, Apple CDN |
| Kernel cache | build `23G90`, the one the OS profile pins |
| Arch | arm64e |

The donor supplies the retained kexts, their addresses and the prelink anchors.
It never runs: the prelink copies the kexts this board needs and rebinds what it
must, and the resulting collection is what boots.

## What this was measured against

| Reference | Use |
|---|---|
| `qusno1/UniXNU-vermeer` @ `2b350fb0` | the only known SM8550 vermeer port that reached `bsd_init`. Used as the structural starting point: board layout, ShengUfs fork, source-storage packaging, the porting record. Its target was iPadOS 27.0.1 / 24A446; this tree retargets the same work at iOS 26.6.2 / 23G90. |
| `UniXNU-sheng` (Xiaomi Pad 6S Pro, SM8550) | same SoC; the reference for `CONFIG_XNU_CRYPTO_BOOTSTRAP="source"` and for the source-storage design |
| `UniXNU-rk3588` / evb10 family | the recorded case where a software `IOAESAccelerator` made Image4's ignition wait end |
| Other UniXNU device repositories (`rmx1971`, `merlinx`, `Pagani_SM8750`) | repository layout conventions: board at root, `.github/workflows/`, `AGENTS.md`, split docs |

## What the observations came from

The numbered checkpoints on screen, and the `PROC:` / `EXIT:` lines, are this
tree's own instrumentation (`extra-patches/overlay-*`, `obs-*`). They are not
upstream features. The gate lifecycle records (`LF`, `GT`, `HT`, `BC`, `SN`) are
likewise local.

## What is not here

- **No Apple binaries.** IPSW contents, DMGs, kernel caches, trust caches and
  policy bundles derived from them stay out of the tree. Recipes take a path and
  verify a digest.
- **No built kernels or images.** They are outputs.
- **No third-party code beyond the pins above.** The board-side C++ under
  `drivers/` and `package/` originates from the reference port named above.

## A note on the reference port

The reference port reached `bsd_init` and then died at launchd with a code
signing kill. It did not reach the Image4 ignition wait this tree is blocked on,
so nothing here should be read as "the reference proved this path works". Where
this tree relies on a reference, it is for structure or for a mechanism that was
observed on the same SoC — not for the conclusion that the blocker is solved.
