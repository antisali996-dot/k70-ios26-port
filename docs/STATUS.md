# Status

## Current stage

**M6 — userland entry, blocked at Image4 ignition.**

The kernel reaches the launchd exec signature check and passes it:

```
PROC: 1 launchd exec process signature accepted
EXIT: 1 init rv=0 ns=0 code=0
```

PID1 does not proceed. It blocks in `_lck_mtx_gate_wait` on the `ignition_blob`
sysctl gate.

## The blocker

Image4 ignition calls `serviceMatching("IOAESAccelerator")` followed by
`waitForMatchingService(UINT64_MAX)` — an unbounded wait. This SoC has no Apple
AES hardware, so no provider ever appears, the gate is never released, and PID1
waits forever.

Lifecycle observation on the good baseline (`boot-life.img`, kernel `bfc73881`)
pinned it down:

```
LF CLOSE/OPEN_ONLY drop=0 ev=0 n=1
LF G=fffffff4ad878f80                  gate, matches the GT record
LF C self=fffffff4ad8ed690 tid=101     the thread that closed it
LF C caller=fffffff008cfd90c cs=1 ds=2 close returned completely
(no LF O record)                       it was never opened again
GT: G=fffffff4ad878f80 C=_lck_mtx_gate_wait+0x2e0
HT FOUND t=0 tid=101 st=9 W=_vm_page_free_wanted C=_vm_pageout_continue
```

tid 101 (kernel_task, later vm_pageout) closes the gate early and goes to sleep.
Nothing opens it. launchd's thread waits on it forever.

## The current attempt

Enable the software AES provider (`NativeAES`) that already exists in the
provider sources, so ignition finds an `IOAESAccelerator` and completes.

This requires the 22 `IOAESAccelerator` base-class addresses to be correct. The
table that shipped was inherited from a different device and every entry was
outside this kernel's address space, so it was rebuilt from this device's own
donor kernelcache.

## Measured state

Four images, all booted on the device:

| Image | Kernel | Furthest checkpoint | PROC/EXIT |
|---|---|---|---|
| `boot-life.img` (good baseline) | `bfc73881` | 407 `SN2 END` | yes, intermittent |
| good kernel through the new packaging | `bfc73881` | 401 `SN2 END`, reaching `Darwin Ignition Sequence` | not this run |
| software AES provider | `ea5fb1c8` | **232, stops** | no |
| same, without the prelink change | `fad165a8` | **232, stops** | no |

Conclusions that follow from this:

1. **The packaging path is sound.** The good kernel packaged by these recipes
   reaches ignition, equivalent to the original image.
2. **The prelink `N_ABS` change is not the cause.** Removing it still stops at 232.
3. **The regression comes from the provider itself.** With it the kernel stops at
   `memorystatus`, well before ignition.

## Where it stops

With the provider, the last line written is:

```
232 , 0MB freed, 0ms elapsed, 0us/process
```

The display is a 40-line ring buffer with 79 columns per line, so a long line is
truncated; that text is the tail of `_memstat_reaper_end_sweep: reaper sweep
ended`. The number 232 is the **last line written**, which is the useful signal —
not the truncated text.

On the good baseline the same message appears at line 369 with `74ms elapsed`,
and the kernel continues through `SN2 BEGIN` to `SN2 END` at 407. With the
provider it stops right after the sweep.

## Non-determinism

The same image does not always reach the same checkpoint. The good baseline
sometimes prints the blue `PROC`/`EXIT` lines and sometimes stops earlier.
Judge a build by the furthest checkpoint reached and whether ignition appears,
not by a single run's last line.

## Next

The provider is interfering with early I/O bring-up, well before the point where
ignition would need it. The direction is to make it appear only when ignition
asks for the service, instead of being registered during `PE_init_iokit`.

Observation points have been added to the provider's start path
(`nativeaes-obs.patch`, `armdriver-obs.patch`) so the next device run shows
whether it is entered, whether the crypto function table was obtained, whether
the known-answer test passed, and whether it registered.

## What is not in question

- Root mount and root authentication pass (M5a/M5b).
- Trust cache and the launchd signature check pass (M6 gate 1).
- The trust-cache query type 3 compatibility fix is in place.
