Rust-Mynewt — engineering instructions for Codex
1. Mission and scope
Build a Rust implementation of the Apache Mynewt core kernel, maintaining source compatibility with existing C applications and the required C/assembly ABI within each linked firmware. This is a replacement of the kernel, not a Rust application wrapper or a new independent RTOS.
- Upstream: https://github.com/apache/mynewt-core
- Baseline: 5501b24b427b9893a119c695050ca0d6689be9a9. Verify with Git; never silently change it.
- Initial MCU: Nordic nRF52840 DK (PCA10056), single-core Cortex-M4F. BSP at baseline: @apache-mynewt-core/hw/bsp/nordic_pca10056.
- Tooling: pinned stable Rust, #![no_std], Cargo, Newt, compatible ARM C compiler and linker. Choose thumbv7em-none-eabi or thumbv7em-none-eabihf based on the actual C ABI and FPU configuration, not merely the CPU model.
- Retain fixed task stacks, original scheduling semantics, C HAL/BSP, drivers, startup, libc, bootloader and NimBLE. Initially retain the upstream architecture port; port its relevant C kernel logic later, with necessary assembly explicitly allowed.
- Keep Apache-2.0 attribution, LICENSE and NOTICE. Record third-party licenses and pinned dependencies.
- Out of scope initially: SMP, new scheduler algorithms, new public API, dynamic stacks, compiler modification, unwinding across C, automatic task recovery, rewriting device drivers or the network stack, all-board support.
- A Rust kernel does not make retained C applications, drivers or arbitrary C FFI calls memory safe. Document the trust boundary and supported configurations.
2. Workflow and reproducibility
Work incrementally. Before editing, inspect the actual workspace, git status and existing project structure. Preserve user changes. Do not overwrite an existing working project, reset history, push, flash hardware, or install privileged dependencies without authorization.

Maintain two build paths: a pristine pinned C baseline and a Rust candidate using the same board, application, compiler options and effective syscfg. Use separate worktrees/checkouts/build directories, or a verified compile-time selection. Ensure Newt resolves @apache-mynewt-core to the intended checkout rather than downloading or building an unmodified copy. Track all kernel modifications in version control (including changes under repos/, which may be ignored by a parent repository). Do not let newt upgrade silently replace the pinned source or dependencies. Record Git SHAs of Newt, NimBLE, MCUboot and other resolved repos, as applicable; record exact Rust, GCC/Clang and linker versions.

Suggested layout (adapt to the actual Newt project):
project/
  AGENTS.md
  project.yml
  apps/kernel_smoke/              # shared C integration test application
  targets/                        # C and Rust targets / configurations
  repos/apache-mynewt-core/       # actual fork checkout used by Newt
    kernel/os/
      src/                        # remaining upstream C implementation
      include/                    # upstream C headers
      rust/                       # Rust Cargo crate or workspace
        Cargo.toml
        src/
          lib.rs
          ffi/
          arch/
          sched.rs
          task.rs
          time.rs
          callout.rs
          eventq.rs
          sem.rs
          mutex.rs
          mempool.rs
          mbuf.rs
          msys.rs
  scripts/                        # build, ABI checks, symbol audits, comparisons
  docs/                           # design, compatibility, safety, progress
  artifacts/                      # logs, maps, size reports (large files may be ignored)
The layout is a proposal; do not create empty implementations just to match it. A separate Newt package for the Rust static library may be appropriate. Avoid accidentally overwriting the kernel's normal C archive when integrating Cargo. Use Newt's supported build hooks/dependencies and actual archive/link rules. Verify that changes in Rust sources, generated configuration and headers trigger rebuilds. Build debug and optimized profiles. Keep a single documented command per build and test workflow; implement scripts rather than leaving only instructions.
3. Non-negotiable implementation rules
1. For each migrated module, inventory exported functions, global data, weak symbols, C inline functions/macros, layout and all callers. Preserve behavior, signatures, return codes, initialization order and external state. Remove/exclude its old implementation from the candidate's build. C shims may bridge macros, compiler attributes, hardware or assembly; they must not conceal the original kernel algorithm.
2. Use extern "C", #[repr(C)] and the correct Rust export syntax for the selected edition. Derive bindings and constants from actual target headers and generated syscfg (including compile flags and target). Do not guess C enum widths, packing, bitfields, alignment, callback ABI or configuration values. If using bindgen, pin it and generate separately for each architecture/configuration. Check C sizeof, _Alignof, offsetof and Rust size_of, align_of, offset_of! against each other. Include os_task, intrusive queue heads and links, semaphore, mutex, event queue, callout, mempool, mbuf and packet headers as they enter scope. Validate assembly offsets and hard/soft-float ABI from the actual linked objects. Keep public C headers unchanged unless a documented, necessary build-only change is approved.
3. C may supply statically allocated objects, stacks, callbacks and interior pointers. Preserve stable addresses and lifetimes; never move externally referenced objects or free C-owned storage. Use raw pointers at the FFI boundary, not long-lived &mut references to shared C/ISR state. Avoid aliased mutable Rust references, references across callbacks or context switches, and static mut references. Keep self-referential intrusive list head initialization correct, including empty lists and pointer-to-pointer back links. Do not substitute a Rust Vec/heap allocation for intrusive queues in the compatibility port.
4. Reproduce the architecture's critical-section semantics: save and restore the previous interrupt mask, including nesting, and honor ISR/task restrictions. Preserve caller-held critical sections and scheduler-lock semantics. Never hold Rust RAII guards, exclusive references or other Rust assumptions across a context switch or callback unless the invariants are explicitly proven. volatile is not a concurrency mechanism. Do not add blocking, heap allocation, or logging to ISR paths unless upstream permits it. Follow the original FPU and stack alignment contract.
5. Prefer small, safe internal functions with audited unsafe boundary/architecture code. Add // SAFETY: comments stating pointer, lifetime, synchronization and ownership invariants; enable unsafe_op_in_unsafe_fn checking. Do not advertise safe wrappers over unconstrained C pointers. Preserve target integer widths, wrapping tick arithmetic, timeout sentinel behavior, and upstream overflow/return conventions. Do not unwind across FFI. Configure embedded panic handling to fail explicitly; avoid silently hanging or hiding errors in tests. No Rust allocator is required for the initial core unless justified.
6. Do not use global --allow-multiple-definition for the accepted candidate. Investigate compiler_builtins/baselibc collisions and resolve specific ownership or build/archive configuration. Audit all intended exports with the final ELF and map file, plus archives or linker trace where needed. nm alone cannot prove a symbol's origin; map entries and build objects must show the Rust provider. Distinguish weak symbols and macros from actual definitions. Keep an explicit allowlist of remaining C/ASM and a denylist of replaced C providers. Do not accept a successful link as proof of migration.
7. Every phase gets tests, actual command logs and a status. Never mark unexecuted tests as passed. Keep upstream tests; do not weaken assertions or change the C test app to conceal incompatibility. Do not silently fall back to C in a Rust test. Host Rust unit tests, Newt native simulator tests, MCU cross-builds, emulator tests (if supported), and hardware tests are different evidence levels. Native simulator may need a 32-bit toolchain/ABI; verify rather than assume the host Rust target. If unavailable, record the blocker, run the remaining checks, and keep the hardware/native gate pending.
4. Milestones and exit criteria
M0 — C baseline and inventory (start here)
- Obtain the pinned upstream source and dependencies, or verify existing checkouts. Record provenance in docs/BASELINE.md and machine-readable toolchain/dependency lock metadata.
- Inventory all top-level kernel/os/src/*.c plus architecture files, headers and tests. Generate docs/MODULES.md: source, exported symbols, callers, config guards, ABI dependencies, intended disposition (Rust / arch / bridge / out-of-scope configuration), tests, status. Determine actual compiled source lists for the selected target, not just total line counts.
- Build the original C blinky and shared C smoke app; set up native selftests and run them against the baseline. Official examples: newt build <target>, newt test @apache-mynewt-core/kernel/os (verify actual package and test configuration). Record failures and environment limitations. Keep ELF, map, size and test logs. Pin dependencies before comparing results.
- Acceptance: reproducible baseline build for selected MCU, source/version proof, module inventory and real test reports. If hardware or native runtime is unavailable, distinguish build-only from runtime evidence.
M1 — Rust static library and ABI plumbing
- Add a minimal no_std Rust kernel crate with staticlib integration via Newt. Keep existing C kernel intact. Add a small C-to-Rust smoke export and invoke it from the shared test app, proving the selected object is actually linked/executed where runtime is available. Do not replace the C application with a Rust blinky.
- Implement configuration propagation, C header bindings, compile-time layout probes, and target ABI validation. Add symbol ownership audit script (machine-readable results), build scripts and host tests for pure code. Resolve specific duplicate symbol conflicts without blanket linker suppression.
- Acceptance: baseline and candidate cross-build, Rust marker symbol proven via map, layout tests and matching ABI, runtime marker confirmed if available. No scheduler rewrite yet.
M2 — Scheduler (os_sched.c)
- Port the complete scheduler module for supported configurations, including externally referenced data and context-switch hook. Preserve ready/sleep intrusive lists and their ABI, priority ordering (smaller numeric value is higher), equal-priority behavior as upstream implements it, suspend/resume nesting, resort/remove, indefinite waits, timeout expiry and wrap-around, waiter removal and tracing/stack-check behavior for enabled options. Use original architecture context-switch/critical-section code and C time/task modules initially. No new scheduling policy.
- Test C-created tasks: priority preemption; sleep and wake; zero/finite/never timeout as appropriate; equal deadline/priority; tick wrap-around; remove/resort; nested scheduler suspend/resume; interactions with C IPC and timer interrupt. Use exact expected event ordering measured from baseline. Test actual scheduler in native simulator or hardware when available.
- Acceptance: old os_sched.c not compiled in candidate, all migrated exports and global symbols verified from Rust, C headers and layout unchanged, upstream tests and shared task/event tests compared against baseline.
M3 — Task management and time/callout
- Port os_task.c, os_time.c, os_callout.c in dependency-respecting small steps. Preserve initialization, idle/main task and caller-supplied stacks, task lifecycle and statistics; tick advance, wrap-around, time conversions, sleep/wakeup and callback ordering. Keep original low-level context switching initially. Inventory other time/cputime and initialization modules before moving them.
- Test repeated task switching, stack alignment/canaries when supported, task creation/removal per upstream contract, timer cancellation/reset, simultaneous expiry, time-wrap boundaries, tickless idle interactions. Use a C high-priority task blocked on an event, an actual timer ISR that posts the event through the permitted API, and a low-priority runnable task; compare order to baseline. Do not treat a software-injected tick as proof of hardware interrupt behavior.
- Acceptance: all replaced providers are Rust; C task/time tests and ABI checks pass at each step; physical interrupt/context-switch test pending if no board.
M4 — IPC
- Port os_sem.c, os_mutex.c, os_eventq.c and any shared wait-queue helper in small steps. Preserve pend/release, ownership/recursion if present, priority inheritance/restoration, error codes, finite/indefinite timeouts and ISR restrictions. Keep callbacks in the correct context. Match original event insertion, duplicate suppression and queue behavior.
- Test semaphore contention and timeout, mutex priority inversion and inheritance/restoration, nested ownership where supported, event coalescing, posting from ISR, cancellation and wake races. Run corresponding upstream tests after every module.
- Acceptance: original C applications use original API; tests compare return values, event order and scheduling behavior; audit symbol provenance.
M5 — Memory and network buffers
- Port os_mempool.c, os_mbuf.c, os_msys.c. Preserve alignment, caller-owned backing storage, free-list semantics, registration, extended pool callbacks, poisoning/guards when enabled, buffer chaining, packet header layout, headroom/tailroom, length accounting, partial failure and cleanup semantics. Do not change C-visible layout or hide use-after-free by allocating replacement buffers.
- Test exhaustion/reuse, free-count invariants, alignment, chain operations, zero/large lengths, partial allocation failure, copy/trim/append as upstream supports, packet headers, msys pool selection, and relevant upstream selftests. Stress with repeated allocate/free operations and deterministic random seeds. Verify C macros against Rust-managed data.
- Acceptance: memory APIs provided by Rust, no C allocator/mbuf algorithm fallback, tests and buffer lifetime review complete. libc allocation outside the selected kernel scope may remain C.
M6 — Finish selected kernel and architecture
- Finish all remaining in-scope modules identified in M0, including kernel initialization, sanity/idle/cputime and relevant configured hooks. Inventory inactive optional modules and explicitly document unsupported configurations; do not count inactive C files as migrated. Port selected architecture-dependent C kernel logic to Rust when feasible while retaining necessary ARM assembly and explicit minimal platform adapters. Preserve reset/startup, interrupt vectors and HAL/BSP contracts.
- Validate PendSV/SVC or other actually used exceptions, saved register sets, stack alignment, FPU configuration/context handling, critical sections, interrupt priority nesting, tickless wake behavior and linker section requirements against original port. Do not claim support for variants not tested.
- Acceptance: no original C core algorithm for the supported config is linked. Publish source/object/symbol manifest, residual C/ASM allowlist with explanations, unsupported-config list, and unsafe boundary audit. All prior tests pass or are explicitly blocked with no false release claim.
M7 — Integration, benchmarking and release candidate
- Build unchanged upstream NimBLE bleprph for both kernels with the same dependency SHAs, BSP, app sources and effective syscfg. Validate boot, advertising, connection/disconnection/reconnection, supported GATT read/write and notifications if applicable to the example, and sustained operation. Record actual peer/device logs. Do not change the application to adapt it to the Rust kernel.
- Compare Flash (loadable code/data, with identical accounting and excluding bootloader if agreed), static RAM (.data/.bss), configured stack/pool bytes, measured stack high-water and pool usage, task switch latency, interrupt-to-task wake latency and critical-section duration. Same board, clock, C options, Rust optimization policy, logging level and workload; state sample size and report min/median/p95/p99/max. Hardware measurements require hardware; never invent results from cross-build or host simulator. Record any deviations.
- Acceptance: reproducible builds, all supported-config compatibility tests and board integration tests pass, manifest proves Rust kernel ownership, results and limits are documented, no known unresolved ABI or safety defect. Keep build-only/partial milestones distinct from a hardware-validated release.
5. Required artifacts and reporting
Maintain docs/PROGRESS.md with milestone, exact commands, expected/actual results, PASS/FAIL/BLOCKED/NOT RUN, changed files, replaced symbols, remaining C/ASM, risks and next actions. Store build/test outputs and SHA/config metadata under an appropriate artifacts directory. Include a per-module ABI/unsafe checklist and reproducible build/test commands in README.

For every Codex task: read this document and progress; inspect source and existing work; implement only the requested milestone; run applicable tests; update records; summarize actual results and blockers. Stop at the milestone boundary rather than starting the next one with an unresolved regression. Do not commit or push unless explicitly requested; provide a reviewable diff/checkpoint.
References
- Pinned scheduler: https://github.com/apache/mynewt-core/blob/5501b24b427b9893a119c695050ca0d6689be9a9/kernel/os/src/os_sched.c
- Pinned kernel: https://github.com/apache/mynewt-core/tree/5501b24b427b9893a119c695050ca0d6689be9a9/kernel/os
- Pinned task header: https://github.com/apache/mynewt-core/blob/5501b24b427b9893a119c695050ca0d6689be9a9/kernel/os/include/os/os_task.h
- Pinned board: https://github.com/apache/mynewt-core/tree/5501b24b427b9893a119c695050ca0d6689be9a9/hw/bsp/nordic_pca10056
- Rust integration: https://mynewt.apache.org/latest/tutorials/other/rust.html (example uses duplicate-symbol suppression; do not carry it over uncritically)
- Newt tests: https://mynewt.apache.org/latest/newt/command_list/newt_test.html
- Native simulator toolchain: https://mynewt.apache.org/latest/get_started/native_install/native_tools.html
- NimBLE: https://github.com/apache/mynewt-nimble
