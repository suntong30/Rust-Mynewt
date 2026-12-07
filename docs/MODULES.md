# Kernel migration inventory

Baseline `5501b24b427b9893a119c695050ca0d6689be9a9`. The reference target is PCA10056 C smoke, debug. The object tables describe the pristine C baseline. The M6 PCA10056 candidate replaces all compiled C algorithms in kernel/os with Rust. Its kernel archive contains HAL_CM4.s and SVC_Table.s. The native simulator uses its original host ABI adapter. [M6 deployment and unsafe boundaries](M6-AUDIT.md).

The source index covers every Git-tracked file in `kernel/os`. It records declarations, signatures, macros, static inline functions, includes, configuration guards, assembly labels and selftest definitions. The compiled-source index covers whole targets, including generated code. [File index](../artifacts/m6/kernel-inventory.json) · [Actual compilation units](../artifacts/m6/compiled-sources.json)

The relocation index lists the referring translation unit, section (usually the calling function), instruction offset and relocation type. It includes callback addresses and data references before section garbage collection. The source-reference index includes declarations and uses in inactive configurations. Indirect runtime dispatch can have several targets. [Relocations](../artifacts/m6/kernel-relocations.json) · [Core source references](../artifacts/m6/kernel-references.json) · [Final ELF providers](../artifacts/m6/ownership.json)

## Module and ABI review

| Source | Planned phase | Interface and unsafe review | Test coverage |
|---|---|---|---|
| `endian.c` | M6 complete | Byte order and unaligned buffers. Byte loads, stores and caller-owned overlapping or interior pointers. | core-check unaligned 16/24/32/64-bit accesses, byte order and overlapping swap |
| `os.c` | M6 complete | Initialization, idle, main and reboot. Static stacks and task addresses, init stages, OS-start flag, optional watchdog callbacks. | smoke, Blinky, native suite startup |
| `os_callout.c` | M3 complete | Tick-ordered callout queue. Embedded event, TAILQ backlinks, reset/cancel races, enqueue in tick context. | upstream callout and eventq, shared simultaneous expiry, rearm/cancel during dispatch, pending event cancellation and SysView order |
| `os_cputime.c` | M6 complete | Hardware timer adapter. HAL timer pointer and callback ABI, busy waits and counter width. | core-check counter rollover, timer cancellation, error forwarding and TIMER0 IRQ |
| `os_cputime_1mhz.c` | M6 complete | 1 MHz conversion branch. Header inlines and out-of-line ns conversions must use the same frequency. | core-check conversion/drop-through cases |
| `os_cputime_high.c` | optional | Higher-frequency conversion branch. Frequency-dependent scaling and integer rounding. | outside selected frequency |
| `os_cputime_pwr2.c` | optional | Power-of-two frequency conversion branch. Shift count derives from the selected frequency. | outside selected frequency |
| `os_dev.c` | M6 complete | Device registry and lifecycle. STAILQ order, driver-owned objects, open reference count and callbacks. | core-check staged and immediate init, critical failure, device ordering, open/suspend/resume |
| `os_error.c` | M6 complete | Kernel-to-system error translation. Check target enum widths and default mapping. | core-check conversion/drop-through cases |
| `os_eventq.c` | M4 complete | Event queues, ownership and polling. STAILQ head points to the last next slot. Callbacks run in consuming task. | upstream eventq/callout, TIMER0 multi-queue posting, duplicates, cancellation/reblock, debug, monitor and SysView |
| `os_heap.c` | M6 complete | Kernel heap wrappers. Mutex protects the original libc allocator when scheduling has started. | core-check libc allocate/reallocate/free |
| `os_mbuf.c` | M5 complete | Packet buffers, chains and message queues. Adjacent packet header, interior data pointers, partial failure and chain cleanup. | upstream mbuf/msys, seeded C chain stress, packet macros, partial allocation and callbacks |
| `os_mempool.c` | M5 complete | Block pools and registry. Alignment and free counts, anonymous free-list head, extended put callback, with optional guards. | upstream mempool/mbuf/msys, LIFO model, low-water mark, guards, poison and callback refusal |
| `os_msys.c` | M5 complete | Size-ordered pool registry. Caller-owned pools, generated backing arrays, optional sanity callback. | upstream msys, size ties, scarcity, two configured pools and sanity thresholds |
| `os_mutex.c` | M4 complete | Mutex pend/release. Recursive owner, wait-list order and priority inheritance/restoration across a switch. | upstream mutex, inversion, timeout during inheritance, recursive release, direct handoff ahead of a ready medium task |
| `os_sanity.c` | M6 complete | Periodic sanity checks. SLIST registration, timestamps, check-in callback and lock lifetime. | core-check recursive checkin, LIFO callbacks and signed deadline assertion |
| `os_sched.c` | M2 complete | Ready/sleep queues and switch hook. C-visible heads, first saved-SP word, wait-object links, tick wrap and nested suspend. | indirect mutex, sem, eventq, callout. Shared task-order tests on ARM and native |
| `os_sem.c` | M4 complete | Token count and waiter wakeups. First-field wait queue, timeout codes, interrupt mask restoration. | upstream sem, 16-bit wrap, finite and indefinite waits, same-priority FIFO after donation, direct handoff |
| `os_stacktrace.c` | M6 conditional | Crash stack address scanning. BSP RAM bounds and linker text symbols before dereferencing a saved SP. | core-check and core-check-opt enable this on ARM; native upstream selftest compiles the diagnostic |
| `os_task.c` | M3 complete | Task creation, removal and statistics. Caller stack, function pointer, intrusive membership, TCB union and stack fill. | native suites, C fixed-stack lifecycle, ID and stats, startup/trace and hardware-timer preemption |
| `os_time.c` | M3 complete | Tick time, wall clock and listeners. Wrapping 32-bit arithmetic, callback list mutation, time conversion sentinels. | upstream time/callout/eventq, signed-half and full tick wrap, UTC carry, listener order and tickless wake |

## PCA10056 objects

Each entry below has a compiled object in the kernel archive. A dash in the live list means the final smoke ELF has no allocated global from that object. GCC can also remove static or inline definitions. Headers and conditional alternatives remain indexed even when the object exports nothing.

### src/arch/cortex_m4/m4/HAL_CM4.s

- Exported functions `PendSV_Handler`, `SVC_Handler`, `SysTick_Handler`, `os_arch_init_task_stack`, `os_default_irq_asm`, `os_set_env`.
- External data `__aeabi_unwind_cpp_pr0`. Weak symbols —.
- Non-allocated or absolute assembler symbols —.
- File-local data —.
- Undefined object references `SVC_Count`, `SVC_Table`, `g_current_task`, `g_os_run_list`, `os_default_irq`, `os_flags`, `timer_handler`.
- Retained globals `PendSV_Handler`, `SVC_Handler`, `SysTick_Handler`, `__aeabi_unwind_cpp_pr0`, `os_arch_init_task_stack`, `os_default_irq_asm`, `os_set_env`.
- Additional source-level function/data definitions —.
- Source conditions `MYNEWT_VAL(HARDFLOAT)`, `MYNEWT_VAL(OS_SYSVIEW)`.
- Referring translation units `boot/startup/src/interrupts.c`, `kernel/os/src/arch/cortex_m4/os_arch_arm.c`.
- Target kernel headers `include/os/os_trace_api.h`.

### src/arch/cortex_m4/m4/SVC_Table.s

- Exported functions —.
- External data —. Weak symbols —.
- Non-allocated or absolute assembler symbols `SVC_Count`, `SVC_Table`.
- File-local data —.
- Undefined object references —.
- Retained globals —.
- Additional source-level function/data definitions —.
- Source conditions —.
- Referring translation units `kernel/os/src/arch/cortex_m4/m4/HAL_CM4.s`.
- Target kernel headers —.

### src/arch/cortex_m4/os_arch_arm.c

- Exported functions `os_arch_ctx_sw`, `os_arch_in_critical`, `os_arch_init`, `os_arch_os_init`, `os_arch_os_start`, `os_arch_restore_sr`, `os_arch_save_sr`, `os_arch_start`, `os_arch_task_stack_init`, `timer_handler`.
- External data `os_flags`. Weak symbols —.
- Non-allocated or absolute assembler symbols —.
- File-local data —.
- Undefined object references `PendSV_Handler`, `SVC_Handler`, `SysTick_Handler`, `g_idle_task`, `g_os_started`, `os_arch_init_task_stack`, `os_default_irq_asm`, `os_init_idle_task`, `os_sched_ctx_sw_hook`, `os_sched_next_task`, `os_sched_set_current_task`, `os_set_env`, `os_tick_init`, `os_time_advance`.
- Retained globals `os_arch_ctx_sw`, `os_arch_in_critical`, `os_arch_init`, `os_arch_os_init`, `os_arch_os_start`, `os_arch_restore_sr`, `os_arch_save_sr`, `os_arch_start`, `os_arch_task_stack_init`, `os_flags`, `timer_handler`.
- Additional source-level function/data definitions —.
- Source conditions `(defined (__CORTEX_M0)) || defined (__CORTEX_M0PLUS)`, `MCU_CRITICAL_BASEPRI`, `MYNEWT_VAL(HARDFLOAT)`.
- Referring translation units `hw/mcu/nordic/nrf52xxx/src/hal_os_tick.c`, `kernel/os/src/arch/cortex_m4/m4/HAL_CM4.s`, `kernel/os/src/arch/cortex_m4/os_fault.c`, `kernel/os/src/os.c`, `kernel/os/src/os_callout.c`, `kernel/os/src/os_dev.c`, `kernel/os/src/os_eventq.c`, `kernel/os/src/os_mbuf.c`, `kernel/os/src/os_mempool.c`, `kernel/os/src/os_mutex.c`, `kernel/os/src/os_sched.c`, `kernel/os/src/os_sem.c`, `kernel/os/src/os_task.c`, `kernel/os/src/os_time.c`, `sys/sysdown/src/sysdown.c`.
- Target kernel headers `include/os/arch/common.h`, `include/os/arch/cortex_m4/os/os_arch.h`, `include/os/endian.h`, `include/os/mynewt.h`, `include/os/os.h`, `include/os/os_callout.h`, `include/os/os_cputime.h`, `include/os/os_dev.h`, `include/os/os_error.h`, `include/os/os_eventq.h`, `include/os/os_fault.h`, `include/os/os_heap.h`, `include/os/os_mbuf.h`, `include/os/os_mempool.h`, `include/os/os_mutex.h`, `include/os/os_sanity.h`, `include/os/os_sched.h`, `include/os/os_sem.h`, `include/os/os_task.h`, `include/os/os_time.h`, `include/os/os_trace_api.h`, `include/os/queue.h`, `include/os/util.h`, `src/os_priv.h`.

### src/arch/cortex_m4/os_fault.c

- Exported functions `__assert_func`, `os_default_irq`.
- External data —. Weak symbols —.
- Non-allocated or absolute assembler symbols —.
- File-local data —.
- Undefined object references `hal_system_reset`, `os_arch_save_sr`.
- Retained globals `__assert_func`, `os_default_irq`.
- Additional source-level function/data definitions —.
- Source conditions `MYNEWT_VAL(OS_ASSERT_CB)`, `MYNEWT_VAL(OS_COREDUMP)`, `MYNEWT_VAL(OS_COREDUMP) && !MYNEWT_VAL(OS_COREDUMP_CB)`, `MYNEWT_VAL(OS_COREDUMP_CB)`, `MYNEWT_VAL(OS_CRASH_LOG)`, `MYNEWT_VAL(OS_CRASH_RESTORE_REGS)`.
- Referring translation units `hw/drivers/uart/uart_hal/src/uart_hal.c`, `hw/hal/src/hal_flash.c`, `hw/mcu/nordic/nrf52xxx/src/hal_i2c.c`, `hw/mcu/nordic/nrf52xxx/src/hal_os_tick.c`, `hw/mcu/nordic/nrf52xxx/src/hal_timer.c`, `hw/mcu/nordic/nrf52xxx/src/hal_uart.c`, `hw/mcu/nordic/nrf52xxx/src/hal_watchdog.c`, `hw/mcu/nordic/nrf52xxx/src/nrf52_clock.c`, `hw/mcu/nordic/nrf52xxx/src/nrf52_periph.c`, `hw/mcu/nordic/nrf_common/src/hal_flash.c`, `hw/mcu/nordic/nrf_common/src/hal_gpio.c`, `kernel/os/src/arch/cortex_m4/m4/HAL_CM4.s`, `kernel/os/src/os.c`, `kernel/os/src/os_callout.c`, `kernel/os/src/os_cputime.c`, `kernel/os/src/os_eventq.c`, `kernel/os/src/os_heap.c`, `kernel/os/src/os_mbuf.c`, `kernel/os/src/os_mutex.c`, `kernel/os/src/os_sanity.c`, `kernel/os/src/os_sched.c`, `kernel/os/src/os_task.c`, `kernel/os/src/os_time.c`, `repos/mcuboot/boot/bootutil/src/bootutil_public.c`, `repos/nordic-nrfx/drivers/src/nrfx_nvmc.c`, `sys/flash_map/src/flash_map.c`, `sys/sysdown/src/sysdown.c`, `sys/sysinit/src/sysinit.c`.
- Target kernel headers `include/os/arch/common.h`, `include/os/arch/cortex_m4/os/os_arch.h`, `include/os/endian.h`, `include/os/mynewt.h`, `include/os/os.h`, `include/os/os_callout.h`, `include/os/os_cputime.h`, `include/os/os_dev.h`, `include/os/os_error.h`, `include/os/os_eventq.h`, `include/os/os_fault.h`, `include/os/os_heap.h`, `include/os/os_mbuf.h`, `include/os/os_mempool.h`, `include/os/os_mutex.h`, `include/os/os_sanity.h`, `include/os/os_sched.h`, `include/os/os_sem.h`, `include/os/os_task.h`, `include/os/os_time.h`, `include/os/os_trace_api.h`, `include/os/queue.h`, `include/os/util.h`, `src/os_priv.h`.

### src/endian.c

- Exported functions `get_be16`, `get_be24`, `get_be32`, `get_be64`, `get_le16`, `get_le24`, `get_le32`, `get_le64`, `put_be16`, `put_be24`, `put_be32`, `put_be64`, `put_le16`, `put_le24`, `put_le32`, `put_le64`, `swap_buf`, `swap_in_place`.
- External data —. Weak symbols —.
- Non-allocated or absolute assembler symbols —.
- File-local data —.
- Undefined object references —.
- Retained globals —.
- Additional source-level function/data definitions —.
- Source conditions —.
- Referring translation units —.
- Target kernel headers `include/os/arch/common.h`, `include/os/arch/cortex_m4/os/os_arch.h`, `include/os/endian.h`, `include/os/mynewt.h`, `include/os/os.h`, `include/os/os_callout.h`, `include/os/os_cputime.h`, `include/os/os_dev.h`, `include/os/os_error.h`, `include/os/os_eventq.h`, `include/os/os_fault.h`, `include/os/os_heap.h`, `include/os/os_mbuf.h`, `include/os/os_mempool.h`, `include/os/os_mutex.h`, `include/os/os_sanity.h`, `include/os/os_sched.h`, `include/os/os_sem.h`, `include/os/os_task.h`, `include/os/os_time.h`, `include/os/os_trace_api.h`, `include/os/queue.h`, `include/os/util.h`.

### src/os.c

- Exported functions `os_idle_task`, `os_init`, `os_init_idle_task`, `os_pkg_init`, `os_reboot`, `os_start`, `os_started`, `os_system_reset`.
- External data `g_idle_task`, `g_os_idle_ctr`, `g_os_main_task`, `g_os_started`. Weak symbols —.
- Non-allocated or absolute assembler symbols —.
- File-local data `g_idle_task_stack`, `g_os_main_stack`.
- Undefined object references `__assert_func`, `g_callout_list`, `g_os_task_list`, `hal_bsp_init`, `hal_debugger_connected`, `hal_system_reset`, `hal_watchdog_enable`, `hal_watchdog_init`, `hal_watchdog_tickle`, `os_arch_os_init`, `os_arch_os_start`, `os_arch_restore_sr`, `os_arch_save_sr`, `os_callout_wakeup_ticks`, `os_dev_initialize_all`, `os_dev_reset`, `os_eventq_dflt_get`, `os_eventq_init`, `os_mempool_module_init`, `os_msys_init`, `os_sanity_init`, `os_sanity_run`, `os_sched_wakeup_ticks`, `os_task_init`, `os_tick_idle`, `os_time_get`, `sysdown`, `sysinit_active`.
- Retained globals `g_idle_task`, `g_os_idle_ctr`, `g_os_main_task`, `g_os_started`, `os_idle_task`, `os_init`, `os_init_idle_task`, `os_pkg_init`, `os_start`, `os_started`.
- Additional source-level function/data definitions —.
- Source conditions `!MYNEWT_VAL(SELFTEST)`, `MYNEWT_VAL(OS_SCHEDULING)`, `MYNEWT_VAL(OS_WATCHDOG_MONITOR)`, `MYNEWT_VAL(RTT)`, `MYNEWT_VAL(WATCHDOG_INTERVAL) - 200 < MYNEWT_VAL(SANITY_INTERVAL)`, `MYNEWT_VAL(WATCHDOG_INTERVAL) < 4000`, `MYNEWT_VAL(WATCHDOG_INTERVAL) > 0`.
- Referring translation units `bin/targets/smoke/generated/src/smoke-sysinit-app.c`, `kernel/os/src/arch/cortex_m4/os_arch_arm.c`, `kernel/os/src/os_heap.c`, `kernel/os/src/os_mutex.c`, `kernel/os/src/os_sanity.c`, `kernel/os/src/os_sem.c`, `kernel/os/src/os_task.c`, `kernel/os/src/os_time.c`, `libc/baselibc/src/start.c`, `sys/sysdown/src/sysdown.c`.
- Target kernel headers `include/os/arch/common.h`, `include/os/arch/cortex_m4/os/os_arch.h`, `include/os/endian.h`, `include/os/mynewt.h`, `include/os/os.h`, `include/os/os_callout.h`, `include/os/os_cputime.h`, `include/os/os_dev.h`, `include/os/os_error.h`, `include/os/os_eventq.h`, `include/os/os_fault.h`, `include/os/os_heap.h`, `include/os/os_mbuf.h`, `include/os/os_mempool.h`, `include/os/os_mutex.h`, `include/os/os_sanity.h`, `include/os/os_sched.h`, `include/os/os_sem.h`, `include/os/os_task.h`, `include/os/os_time.h`, `include/os/os_trace_api.h`, `include/os/queue.h`, `include/os/util.h`, `src/os_priv.h`.

### src/os_callout.c

- Exported functions `os_callout_init`, `os_callout_remaining_ticks`, `os_callout_reset`, `os_callout_stop`, `os_callout_tick`, `os_callout_wakeup_ticks`.
- External data `g_callout_list`. Weak symbols —.
- Non-allocated or absolute assembler symbols —.
- File-local data —.
- Undefined object references `__assert_func`, `hal_debugger_connected`, `memset`, `os_arch_in_critical`, `os_arch_restore_sr`, `os_arch_save_sr`, `os_eventq_put`, `os_eventq_remove`, `os_time_get`.
- Retained globals `g_callout_list`, `os_callout_tick`, `os_callout_wakeup_ticks`.
- Additional source-level function/data definitions —.
- Source conditions `!MYNEWT_VAL(OS_SYSVIEW_TRACE_CALLOUT)`.
- Referring translation units `kernel/os/src/os.c`, `kernel/os/src/os_time.c`, `sys/sysdown/src/sysdown.c`.
- Target kernel headers `include/os/arch/common.h`, `include/os/arch/cortex_m4/os/os_arch.h`, `include/os/endian.h`, `include/os/mynewt.h`, `include/os/os.h`, `include/os/os_callout.h`, `include/os/os_cputime.h`, `include/os/os_dev.h`, `include/os/os_error.h`, `include/os/os_eventq.h`, `include/os/os_fault.h`, `include/os/os_heap.h`, `include/os/os_mbuf.h`, `include/os/os_mempool.h`, `include/os/os_mutex.h`, `include/os/os_sanity.h`, `include/os/os_sched.h`, `include/os/os_sem.h`, `include/os/os_task.h`, `include/os/os_time.h`, `include/os/os_trace_api.h`, `include/os/queue.h`, `include/os/util.h`, `src/os_priv.h`.

### src/os_cputime.c

- Exported functions `os_cputime_delay_nsecs`, `os_cputime_delay_ticks`, `os_cputime_delay_usecs`, `os_cputime_get32`, `os_cputime_init`, `os_cputime_timer_init`, `os_cputime_timer_relative`, `os_cputime_timer_start`, `os_cputime_timer_stop`.
- External data —. Weak symbols —.
- Non-allocated or absolute assembler symbols —.
- File-local data —.
- Undefined object references `__assert_func`, `hal_debugger_connected`, `hal_timer_config`, `hal_timer_read`, `hal_timer_set_cb`, `hal_timer_start_at`, `hal_timer_stop`, `os_cputime_nsecs_to_ticks`.
- Retained globals `os_cputime_init`.
- Additional source-level function/data definitions `g_os_cputime`.
- Source conditions `!defined(OS_CPUTIME_FREQ_PWR2)`, `defined(OS_CPUTIME_FREQ_HIGH)`.
- Referring translation units `hw/mcu/nordic/nrf52xxx/src/hal_i2c.c`, `hw/mcu/nordic/nrf52xxx/src/nrf52_periph.c`.
- Target kernel headers `include/os/arch/common.h`, `include/os/arch/cortex_m4/os/os_arch.h`, `include/os/endian.h`, `include/os/mynewt.h`, `include/os/os.h`, `include/os/os_callout.h`, `include/os/os_cputime.h`, `include/os/os_dev.h`, `include/os/os_error.h`, `include/os/os_eventq.h`, `include/os/os_fault.h`, `include/os/os_heap.h`, `include/os/os_mbuf.h`, `include/os/os_mempool.h`, `include/os/os_mutex.h`, `include/os/os_sanity.h`, `include/os/os_sched.h`, `include/os/os_sem.h`, `include/os/os_task.h`, `include/os/os_time.h`, `include/os/os_trace_api.h`, `include/os/queue.h`, `include/os/util.h`.

### src/os_cputime_1mhz.c

- Exported functions `os_cputime_nsecs_to_ticks`, `os_cputime_ticks_to_nsecs`.
- External data —. Weak symbols —.
- Non-allocated or absolute assembler symbols —.
- File-local data —.
- Undefined object references —.
- Retained globals —.
- Additional source-level function/data definitions —.
- Source conditions `defined(OS_CPUTIME_FREQ_1MHZ)`.
- Referring translation units `kernel/os/src/os_cputime.c`.
- Target kernel headers `include/os/arch/common.h`, `include/os/arch/cortex_m4/os/os_arch.h`, `include/os/endian.h`, `include/os/mynewt.h`, `include/os/os.h`, `include/os/os_callout.h`, `include/os/os_cputime.h`, `include/os/os_dev.h`, `include/os/os_error.h`, `include/os/os_eventq.h`, `include/os/os_fault.h`, `include/os/os_heap.h`, `include/os/os_mbuf.h`, `include/os/os_mempool.h`, `include/os/os_mutex.h`, `include/os/os_sanity.h`, `include/os/os_sched.h`, `include/os/os_sem.h`, `include/os/os_task.h`, `include/os/os_time.h`, `include/os/os_trace_api.h`, `include/os/queue.h`, `include/os/util.h`.

### src/os_cputime_high.c

- Exported functions —.
- External data —. Weak symbols —.
- Non-allocated or absolute assembler symbols —.
- File-local data —.
- Undefined object references —.
- Retained globals —.
- Additional source-level function/data definitions `os_cputime_nsecs_to_ticks`, `os_cputime_ticks_to_nsecs`, `os_cputime_ticks_to_usecs`, `os_cputime_usecs_to_ticks`.
- Source conditions `defined(OS_CPUTIME_FREQ_HIGH)`.
- Referring translation units —.
- Target kernel headers `include/os/arch/common.h`, `include/os/arch/cortex_m4/os/os_arch.h`, `include/os/endian.h`, `include/os/mynewt.h`, `include/os/os.h`, `include/os/os_callout.h`, `include/os/os_cputime.h`, `include/os/os_dev.h`, `include/os/os_error.h`, `include/os/os_eventq.h`, `include/os/os_fault.h`, `include/os/os_heap.h`, `include/os/os_mbuf.h`, `include/os/os_mempool.h`, `include/os/os_mutex.h`, `include/os/os_sanity.h`, `include/os/os_sched.h`, `include/os/os_sem.h`, `include/os/os_task.h`, `include/os/os_time.h`, `include/os/os_trace_api.h`, `include/os/queue.h`, `include/os/util.h`.

### src/os_cputime_pwr2.c

- Exported functions —.
- External data —. Weak symbols —.
- Non-allocated or absolute assembler symbols —.
- File-local data —.
- Undefined object references —.
- Retained globals —.
- Additional source-level function/data definitions `os_cputime_ticks_to_usecs`, `os_cputime_usecs_to_ticks`.
- Source conditions `defined(OS_CPUTIME_FREQ_PWR2)`.
- Referring translation units —.
- Target kernel headers `include/os/arch/common.h`, `include/os/arch/cortex_m4/os/os_arch.h`, `include/os/endian.h`, `include/os/mynewt.h`, `include/os/os.h`, `include/os/os_callout.h`, `include/os/os_cputime.h`, `include/os/os_dev.h`, `include/os/os_error.h`, `include/os/os_eventq.h`, `include/os/os_fault.h`, `include/os/os_heap.h`, `include/os/os_mbuf.h`, `include/os/os_mempool.h`, `include/os/os_mutex.h`, `include/os/os_sanity.h`, `include/os/os_sched.h`, `include/os/os_sem.h`, `include/os/os_task.h`, `include/os/os_time.h`, `include/os/os_trace_api.h`, `include/os/queue.h`, `include/os/util.h`.

### src/os_dev.c

- Exported functions `os_dev_close`, `os_dev_create`, `os_dev_initialize_all`, `os_dev_lookup`, `os_dev_open`, `os_dev_reset`, `os_dev_resume`, `os_dev_resume_all`, `os_dev_suspend`, `os_dev_suspend_all`, `os_dev_walk`.
- External data —. Weak symbols —.
- Non-allocated or absolute assembler symbols —.
- File-local data `g_os_dev_init_stage`, `g_os_dev_list`.
- Undefined object references `os_arch_restore_sr`, `os_arch_save_sr`, `strcmp`.
- Retained globals `os_dev_create`, `os_dev_initialize_all`, `os_dev_reset`.
- Additional source-level function/data definitions —.
- Source conditions —.
- Referring translation units `hw/mcu/nordic/nrf52xxx/src/nrf52_periph.c`, `kernel/os/src/os.c`.
- Target kernel headers `include/os/arch/common.h`, `include/os/arch/cortex_m4/os/os_arch.h`, `include/os/endian.h`, `include/os/mynewt.h`, `include/os/os.h`, `include/os/os_callout.h`, `include/os/os_cputime.h`, `include/os/os_dev.h`, `include/os/os_error.h`, `include/os/os_eventq.h`, `include/os/os_fault.h`, `include/os/os_heap.h`, `include/os/os_mbuf.h`, `include/os/os_mempool.h`, `include/os/os_mutex.h`, `include/os/os_sanity.h`, `include/os/os_sched.h`, `include/os/os_sem.h`, `include/os/os_task.h`, `include/os/os_time.h`, `include/os/os_trace_api.h`, `include/os/queue.h`, `include/os/util.h`.

### src/os_error.c

- Exported functions `os_error_to_sys`.
- External data —. Weak symbols —.
- Non-allocated or absolute assembler symbols —.
- File-local data —.
- Undefined object references —.
- Retained globals —.
- Additional source-level function/data definitions —.
- Source conditions —.
- Referring translation units —.
- Target kernel headers `include/os/os_error.h`.

### src/os_eventq.c

- Exported functions `os_eventq_designate`, `os_eventq_dflt_get`, `os_eventq_get`, `os_eventq_get_no_wait`, `os_eventq_init`, `os_eventq_inited`, `os_eventq_loop`, `os_eventq_poll`, `os_eventq_put`, `os_eventq_remove`, `os_eventq_run`, `os_eventq_task_handler`.
- External data —. Weak symbols —.
- Non-allocated or absolute assembler symbols —.
- File-local data `os_eventq_main`.
- Undefined object references `__assert_func`, `hal_debugger_connected`, `os_arch_restore_sr`, `os_arch_save_sr`, `os_sched`, `os_sched_get_current_task`, `os_sched_sleep`, `os_sched_wakeup`.
- Retained globals `os_eventq_dflt_get`, `os_eventq_get`, `os_eventq_get_no_wait`, `os_eventq_init`, `os_eventq_inited`, `os_eventq_loop`, `os_eventq_put`, `os_eventq_run`.
- Additional source-level function/data definitions —.
- Source conditions `!MYNEWT_VAL(OS_SYSVIEW_TRACE_EVENTQ)`, `MYNEWT_VAL(OS_EVENTQ_DEBUG)`, `MYNEWT_VAL(OS_EVENTQ_MONITOR)`.
- Referring translation units `apps/kernel_smoke/src/main.c`, `kernel/os/src/os.c`, `kernel/os/src/os_callout.c`, `kernel/os/src/os_mbuf.c`, `sys/sysdown/src/sysdown.c`.
- Target kernel headers `include/os/arch/common.h`, `include/os/arch/cortex_m4/os/os_arch.h`, `include/os/endian.h`, `include/os/mynewt.h`, `include/os/os.h`, `include/os/os_callout.h`, `include/os/os_cputime.h`, `include/os/os_dev.h`, `include/os/os_error.h`, `include/os/os_eventq.h`, `include/os/os_fault.h`, `include/os/os_heap.h`, `include/os/os_mbuf.h`, `include/os/os_mempool.h`, `include/os/os_mutex.h`, `include/os/os_sanity.h`, `include/os/os_sched.h`, `include/os/os_sem.h`, `include/os/os_task.h`, `include/os/os_time.h`, `include/os/os_trace_api.h`, `include/os/queue.h`, `include/os/util.h`.

### src/os_heap.c

- Exported functions `os_free`, `os_malloc`, `os_realloc`.
- External data —. Weak symbols —.
- Non-allocated or absolute assembler symbols —.
- File-local data `os_malloc_mutex`.
- Undefined object references `__assert_func`, `free`, `g_os_started`, `hal_debugger_connected`, `malloc`, `os_mutex_pend`, `os_mutex_release`, `realloc`.
- Retained globals —.
- Additional source-level function/data definitions —.
- Source conditions `MYNEWT_VAL(OS_SCHEDULING)`.
- Referring translation units —.
- Target kernel headers `include/os/arch/common.h`, `include/os/arch/cortex_m4/os/os_arch.h`, `include/os/endian.h`, `include/os/mynewt.h`, `include/os/os.h`, `include/os/os_callout.h`, `include/os/os_cputime.h`, `include/os/os_dev.h`, `include/os/os_error.h`, `include/os/os_eventq.h`, `include/os/os_fault.h`, `include/os/os_heap.h`, `include/os/os_mbuf.h`, `include/os/os_mempool.h`, `include/os/os_mutex.h`, `include/os/os_sanity.h`, `include/os/os_sched.h`, `include/os/os_sem.h`, `include/os/os_task.h`, `include/os/os_time.h`, `include/os/os_trace_api.h`, `include/os/queue.h`, `include/os/util.h`.

### src/os_mbuf.c

- Exported functions `os_mbuf_adj`, `os_mbuf_append`, `os_mbuf_appendfrom`, `os_mbuf_cmpf`, `os_mbuf_cmpm`, `os_mbuf_concat`, `os_mbuf_copydata`, `os_mbuf_copyinto`, `os_mbuf_dup`, `os_mbuf_extend`, `os_mbuf_free`, `os_mbuf_free_chain`, `os_mbuf_get`, `os_mbuf_get_pkthdr`, `os_mbuf_len`, `os_mbuf_off`, `os_mbuf_pack_chains`, `os_mbuf_pool_init`, `os_mbuf_prepend`, `os_mbuf_prepend_pullup`, `os_mbuf_pullup`, `os_mbuf_trim_front`, `os_mbuf_widen`, `os_mqueue_get`, `os_mqueue_init`, `os_mqueue_put`.
- External data —. Weak symbols —.
- Non-allocated or absolute assembler symbols —.
- File-local data —.
- Undefined object references `__assert_func`, `hal_debugger_connected`, `memcmp`, `memcpy`, `memmove`, `os_arch_restore_sr`, `os_arch_save_sr`, `os_eventq_put`, `os_memblock_get`, `os_memblock_put`.
- Retained globals `os_mbuf_pool_init`.
- Additional source-level function/data definitions —.
- Source conditions `!MYNEWT_VAL(OS_SYSVIEW_TRACE_MBUF)`.
- Referring translation units `kernel/os/src/os_msys.c`, `util/mem/src/mem.c`.
- Target kernel headers `include/os/arch/common.h`, `include/os/arch/cortex_m4/os/os_arch.h`, `include/os/endian.h`, `include/os/mynewt.h`, `include/os/os.h`, `include/os/os_callout.h`, `include/os/os_cputime.h`, `include/os/os_dev.h`, `include/os/os_error.h`, `include/os/os_eventq.h`, `include/os/os_fault.h`, `include/os/os_heap.h`, `include/os/os_mbuf.h`, `include/os/os_mempool.h`, `include/os/os_mutex.h`, `include/os/os_sanity.h`, `include/os/os_sched.h`, `include/os/os_sem.h`, `include/os/os_task.h`, `include/os/os_time.h`, `include/os/os_trace_api.h`, `include/os/queue.h`, `include/os/util.h`.

### src/os_mempool.c

- Exported functions `os_memblock_from`, `os_memblock_get`, `os_memblock_put`, `os_memblock_put_from_cb`, `os_mempool_clear`, `os_mempool_ext_init`, `os_mempool_get`, `os_mempool_info_get_next`, `os_mempool_init`, `os_mempool_is_sane`, `os_mempool_module_init`, `os_mempool_unregister`.
- External data `g_os_mempool_list`. Weak symbols —.
- Non-allocated or absolute assembler symbols —.
- File-local data —.
- Undefined object references `os_arch_restore_sr`, `os_arch_save_sr`, `strcmp`, `strncat`.
- Retained globals `g_os_mempool_list`, `os_mempool_init`, `os_mempool_module_init`.
- Additional source-level function/data definitions —.
- Source conditions `!MYNEWT_VAL(OS_SYSVIEW_TRACE_MEMPOOL)`, `MYNEWT_VAL(OS_MEMPOOL_CHECK)`, `MYNEWT_VAL(OS_MEMPOOL_GUARD)`, `MYNEWT_VAL(OS_MEMPOOL_POISON)`.
- Referring translation units `kernel/os/src/os.c`, `kernel/os/src/os_mbuf.c`, `util/mem/src/mem.c`.
- Target kernel headers `include/os/arch/common.h`, `include/os/arch/cortex_m4/os/os_arch.h`, `include/os/endian.h`, `include/os/mynewt.h`, `include/os/os.h`, `include/os/os_callout.h`, `include/os/os_cputime.h`, `include/os/os_dev.h`, `include/os/os_error.h`, `include/os/os_eventq.h`, `include/os/os_fault.h`, `include/os/os_heap.h`, `include/os/os_mbuf.h`, `include/os/os_mempool.h`, `include/os/os_mutex.h`, `include/os/os_sanity.h`, `include/os/os_sched.h`, `include/os/os_sem.h`, `include/os/os_task.h`, `include/os/os_time.h`, `include/os/os_trace_api.h`, `include/os/queue.h`, `include/os/util.h`.

### src/os_msys.c

- Exported functions `os_msys_count`, `os_msys_get`, `os_msys_get_pkthdr`, `os_msys_init`, `os_msys_num_free`, `os_msys_register`, `os_msys_reset`.
- External data —. Weak symbols —.
- Non-allocated or absolute assembler symbols —.
- File-local data `g_msys_pool_list`, `os_msys_1_data`, `os_msys_1_mbuf_pool`, `os_msys_1_mempool`.
- Undefined object references `hal_debugger_connected`, `mem_init_mbuf_pool`, `os_mbuf_get`, `os_mbuf_get_pkthdr`, `sysinit_panic_cb`.
- Retained globals `os_msys_init`, `os_msys_register`, `os_msys_reset`.
- Additional source-level function/data definitions `get_msys_pool_list`.
- Source conditions `MYNEWT_VAL(MSYS_1_BLOCK_COUNT) > 0`, `MYNEWT_VAL(MSYS_2_BLOCK_COUNT) > 0`, `MYNEWT_VAL(SELFTEST)`, `OS_MSYS_SANITY_ENABLED`.
- Referring translation units `kernel/os/src/os.c`.
- Target kernel headers `include/os/arch/common.h`, `include/os/arch/cortex_m4/os/os_arch.h`, `include/os/endian.h`, `include/os/mynewt.h`, `include/os/os.h`, `include/os/os_callout.h`, `include/os/os_cputime.h`, `include/os/os_dev.h`, `include/os/os_error.h`, `include/os/os_eventq.h`, `include/os/os_fault.h`, `include/os/os_heap.h`, `include/os/os_mbuf.h`, `include/os/os_mempool.h`, `include/os/os_mutex.h`, `include/os/os_sanity.h`, `include/os/os_sched.h`, `include/os/os_sem.h`, `include/os/os_task.h`, `include/os/os_time.h`, `include/os/os_trace_api.h`, `include/os/queue.h`, `include/os/util.h`, `src/os_priv.h`.

### src/os_mutex.c

- Exported functions `os_mutex_init`, `os_mutex_pend`, `os_mutex_release`.
- External data —. Weak symbols —.
- Non-allocated or absolute assembler symbols —.
- File-local data —.
- Undefined object references `__assert_func`, `g_os_started`, `hal_debugger_connected`, `os_arch_restore_sr`, `os_arch_save_sr`, `os_sched`, `os_sched_get_current_task`, `os_sched_next_task`, `os_sched_resort`, `os_sched_sleep`, `os_sched_wakeup`.
- Retained globals `os_mutex_init`, `os_mutex_pend`, `os_mutex_release`.
- Additional source-level function/data definitions —.
- Source conditions `!MYNEWT_VAL(OS_SYSVIEW_TRACE_MUTEX)`.
- Referring translation units `kernel/os/src/os_heap.c`, `kernel/os/src/os_sanity.c`, `util/rwlock/src/rwlock.c`.
- Target kernel headers `include/os/arch/common.h`, `include/os/arch/cortex_m4/os/os_arch.h`, `include/os/endian.h`, `include/os/mynewt.h`, `include/os/os.h`, `include/os/os_callout.h`, `include/os/os_cputime.h`, `include/os/os_dev.h`, `include/os/os_error.h`, `include/os/os_eventq.h`, `include/os/os_fault.h`, `include/os/os_heap.h`, `include/os/os_mbuf.h`, `include/os/os_mempool.h`, `include/os/os_mutex.h`, `include/os/os_sanity.h`, `include/os/os_sched.h`, `include/os/os_sem.h`, `include/os/os_task.h`, `include/os/os_time.h`, `include/os/os_trace_api.h`, `include/os/queue.h`, `include/os/util.h`.

### src/os_sanity.c

- Exported functions `os_sanity_check_init`, `os_sanity_check_register`, `os_sanity_check_reset`, `os_sanity_init`, `os_sanity_run`, `os_sanity_task_checkin`.
- External data `g_os_sanity_check_list`, `g_os_sanity_check_mu`. Weak symbols —.
- Non-allocated or absolute assembler symbols —.
- File-local data —.
- Undefined object references `__assert_func`, `g_os_started`, `hal_debugger_connected`, `os_mutex_init`, `os_mutex_pend`, `os_mutex_release`, `os_sched_get_current_task`, `os_time_get`.
- Retained globals `g_os_sanity_check_list`, `g_os_sanity_check_mu`, `os_sanity_check_init`, `os_sanity_check_register`, `os_sanity_init`, `os_sanity_run`.
- Additional source-level function/data definitions —.
- Source conditions —.
- Referring translation units `kernel/os/src/os.c`, `kernel/os/src/os_task.c`.
- Target kernel headers `include/os/arch/common.h`, `include/os/arch/cortex_m4/os/os_arch.h`, `include/os/endian.h`, `include/os/mynewt.h`, `include/os/os.h`, `include/os/os_callout.h`, `include/os/os_cputime.h`, `include/os/os_dev.h`, `include/os/os_error.h`, `include/os/os_eventq.h`, `include/os/os_fault.h`, `include/os/os_heap.h`, `include/os/os_mbuf.h`, `include/os/os_mempool.h`, `include/os/os_mutex.h`, `include/os/os_sanity.h`, `include/os/os_sched.h`, `include/os/os_sem.h`, `include/os/os_task.h`, `include/os/os_time.h`, `include/os/os_trace_api.h`, `include/os/queue.h`, `include/os/util.h`.

### src/os_sched.c

- Exported functions `os_sched`, `os_sched_ctx_sw_hook`, `os_sched_get_current_task`, `os_sched_insert`, `os_sched_next_task`, `os_sched_os_timer_exp`, `os_sched_remove`, `os_sched_resort`, `os_sched_resume`, `os_sched_set_current_task`, `os_sched_sleep`, `os_sched_suspend`, `os_sched_wakeup`, `os_sched_wakeup_ticks`.
- External data `g_current_task`, `g_os_last_ctx_sw_time`, `g_os_run_list`, `g_os_sleep_list`. Weak symbols —.
- Non-allocated or absolute assembler symbols —.
- File-local data `os_sched_lock_count`.
- Undefined object references `__assert_func`, `g_os_task_list`, `g_os_time`, `hal_debugger_connected`, `os_arch_ctx_sw`, `os_arch_in_critical`, `os_arch_restore_sr`, `os_arch_save_sr`, `os_time_get`.
- Retained globals `g_current_task`, `g_os_last_ctx_sw_time`, `g_os_run_list`, `g_os_sleep_list`, `os_sched`, `os_sched_ctx_sw_hook`, `os_sched_get_current_task`, `os_sched_insert`, `os_sched_next_task`, `os_sched_os_timer_exp`, `os_sched_resort`, `os_sched_set_current_task`, `os_sched_sleep`, `os_sched_wakeup`, `os_sched_wakeup_ticks`.
- Additional source-level function/data definitions —.
- Source conditions `MYNEWT_VAL(OS_CTX_SW_STACK_CHECK)`, `MYNEWT_VAL(OS_TASK_RUN_TIME_CPUTIME)`.
- Referring translation units `kernel/os/src/arch/cortex_m4/m4/HAL_CM4.s`, `kernel/os/src/arch/cortex_m4/os_arch_arm.c`, `kernel/os/src/os.c`, `kernel/os/src/os_eventq.c`, `kernel/os/src/os_mutex.c`, `kernel/os/src/os_sanity.c`, `kernel/os/src/os_sem.c`, `kernel/os/src/os_task.c`, `kernel/os/src/os_time.c`.
- Target kernel headers `include/os/arch/common.h`, `include/os/arch/cortex_m4/os/os_arch.h`, `include/os/endian.h`, `include/os/mynewt.h`, `include/os/os.h`, `include/os/os_callout.h`, `include/os/os_cputime.h`, `include/os/os_dev.h`, `include/os/os_error.h`, `include/os/os_eventq.h`, `include/os/os_fault.h`, `include/os/os_heap.h`, `include/os/os_mbuf.h`, `include/os/os_mempool.h`, `include/os/os_mutex.h`, `include/os/os_sanity.h`, `include/os/os_sched.h`, `include/os/os_sem.h`, `include/os/os_task.h`, `include/os/os_time.h`, `include/os/os_trace_api.h`, `include/os/queue.h`, `include/os/util.h`, `src/os_priv.h`.

### src/os_sem.c

- Exported functions `os_sem_init`, `os_sem_pend`, `os_sem_release`.
- External data —. Weak symbols —.
- Non-allocated or absolute assembler symbols —.
- File-local data —.
- Undefined object references `g_os_started`, `os_arch_restore_sr`, `os_arch_save_sr`, `os_sched`, `os_sched_get_current_task`, `os_sched_sleep`, `os_sched_wakeup`.
- Retained globals `os_sem_init`, `os_sem_pend`, `os_sem_release`.
- Additional source-level function/data definitions —.
- Source conditions `!MYNEWT_VAL(OS_SYSVIEW_TRACE_SEM)`.
- Referring translation units `apps/kernel_smoke/src/main.c`, `util/rwlock/src/rwlock.c`.
- Target kernel headers `include/os/arch/common.h`, `include/os/arch/cortex_m4/os/os_arch.h`, `include/os/endian.h`, `include/os/mynewt.h`, `include/os/os.h`, `include/os/os_callout.h`, `include/os/os_cputime.h`, `include/os/os_dev.h`, `include/os/os_error.h`, `include/os/os_eventq.h`, `include/os/os_fault.h`, `include/os/os_heap.h`, `include/os/os_mbuf.h`, `include/os/os_mempool.h`, `include/os/os_mutex.h`, `include/os/os_sanity.h`, `include/os/os_sched.h`, `include/os/os_sem.h`, `include/os/os_task.h`, `include/os/os_time.h`, `include/os/os_trace_api.h`, `include/os/queue.h`, `include/os/util.h`.

### src/os_stacktrace.c

- Exported functions —.
- External data —. Weak symbols —.
- Non-allocated or absolute assembler symbols —.
- File-local data —.
- Undefined object references —.
- Retained globals —.
- Additional source-level function/data definitions `os_stacktrace`.
- Source conditions `MYNEWT_VAL(OS_CRASH_STACKTRACE)`.
- Referring translation units —.
- Target kernel headers `include/os/arch/common.h`, `include/os/arch/cortex_m4/os/os_arch.h`, `include/os/endian.h`, `include/os/mynewt.h`, `include/os/os.h`, `include/os/os_callout.h`, `include/os/os_cputime.h`, `include/os/os_dev.h`, `include/os/os_error.h`, `include/os/os_eventq.h`, `include/os/os_fault.h`, `include/os/os_heap.h`, `include/os/os_mbuf.h`, `include/os/os_mempool.h`, `include/os/os_mutex.h`, `include/os/os_sanity.h`, `include/os/os_sched.h`, `include/os/os_sem.h`, `include/os/os_task.h`, `include/os/os_time.h`, `include/os/os_trace_api.h`, `include/os/queue.h`, `include/os/util.h`.

### src/os_task.c

- Exported functions `os_task_count`, `os_task_info_get`, `os_task_info_get_next`, `os_task_init`, `os_task_remove`, `os_task_stacktop_get`.
- External data `g_os_task_list`, `g_task_id`. Weak symbols —.
- Non-allocated or absolute assembler symbols —.
- File-local data —.
- Undefined object references `__assert_func`, `hal_debugger_connected`, `memset`, `os_arch_restore_sr`, `os_arch_save_sr`, `os_arch_task_stack_init`, `os_sanity_check_init`, `os_sanity_check_register`, `os_sched`, `os_sched_get_current_task`, `os_sched_insert`, `os_sched_remove`, `os_started`, `strncat`.
- Retained globals `g_os_task_list`, `g_task_id`, `os_task_init`, `os_task_stacktop_get`.
- Additional source-level function/data definitions —.
- Source conditions —.
- Referring translation units `kernel/os/src/os.c`, `kernel/os/src/os_sched.c`.
- Target kernel headers `include/os/arch/common.h`, `include/os/arch/cortex_m4/os/os_arch.h`, `include/os/endian.h`, `include/os/mynewt.h`, `include/os/os.h`, `include/os/os_callout.h`, `include/os/os_cputime.h`, `include/os/os_dev.h`, `include/os/os_error.h`, `include/os/os_eventq.h`, `include/os/os_fault.h`, `include/os/os_heap.h`, `include/os/os_mbuf.h`, `include/os/os_mempool.h`, `include/os/os_mutex.h`, `include/os/os_sanity.h`, `include/os/os_sched.h`, `include/os/os_sem.h`, `include/os/os_task.h`, `include/os/os_time.h`, `include/os/os_trace_api.h`, `include/os/queue.h`, `include/os/util.h`, `src/os_priv.h`.

### src/os_time.c

- Exported functions `os_get_uptime`, `os_get_uptime_usec`, `os_gettimeofday`, `os_settimeofday`, `os_time_advance`, `os_time_change_listen`, `os_time_change_remove`, `os_time_delay`, `os_time_get`, `os_time_is_set`, `os_time_ms_to_ticks`, `os_time_ticks_to_ms`.
- External data `g_os_time`. Weak symbols —.
- Non-allocated or absolute assembler symbols —.
- File-local data `basetod`, `os_time_change_listeners`.
- Undefined object references `__aeabi_uldivmod`, `__assert_func`, `hal_debugger_connected`, `os_arch_restore_sr`, `os_arch_save_sr`, `os_callout_tick`, `os_sched`, `os_sched_get_current_task`, `os_sched_os_timer_exp`, `os_sched_sleep`, `os_started`.
- Retained globals `g_os_time`, `os_time_advance`, `os_time_get`.
- Additional source-level function/data definitions `basetod`.
- Source conditions `MYNEWT_VAL(OS_SCHEDULING)`, `MYNEWT_VAL(OS_TIME_DEBUG)`, `OS_TICKS_PER_SEC == 1000`.
- Referring translation units `hw/drivers/uart/uart_hal/src/uart_hal.c`, `hw/mcu/nordic/nrf52xxx/src/hal_i2c.c`, `hw/mcu/nordic/nrf52xxx/src/hal_os_tick.c`, `kernel/os/src/arch/cortex_m4/os_arch_arm.c`, `kernel/os/src/os.c`, `kernel/os/src/os_callout.c`, `kernel/os/src/os_sanity.c`, `kernel/os/src/os_sched.c`.
- Target kernel headers `include/os/arch/common.h`, `include/os/arch/cortex_m4/os/os_arch.h`, `include/os/endian.h`, `include/os/mynewt.h`, `include/os/os.h`, `include/os/os_callout.h`, `include/os/os_cputime.h`, `include/os/os_dev.h`, `include/os/os_error.h`, `include/os/os_eventq.h`, `include/os/os_fault.h`, `include/os/os_heap.h`, `include/os/os_mbuf.h`, `include/os/os_mempool.h`, `include/os/os_mutex.h`, `include/os/os_sanity.h`, `include/os/os_sched.h`, `include/os/os_sem.h`, `include/os/os_task.h`, `include/os/os_time.h`, `include/os/os_trace_api.h`, `include/os/queue.h`, `include/os/util.h`.

## Architecture and packages

The original C baseline selects `os_arch_arm.c`, `os_fault.c`, `m4/HAL_CM4.s` and `m4/SVC_Table.s`. In M6 Rust owns stack construction, vector and exception priority policy, mask transitions, clock startup and fault dispatch. The two original assembly objects retain exception entry/return and the SVC table. PendSV loads/stores the first TCB word and saves R4–R11. The selected soft-float path omits the conditional S16–S31 block. The native test port uses its own `os_arch.c`, stack-frame assembly, host signal masks and `kernel/sim`. The remaining architecture families are outside this configuration.

`kernel/os/pkg.yml` depends on sys/sys, sys/sysdown, sys/sysinit and util/mem and requests the console API. OS_CLI, OS_COREDUMP, BSP_SIMULATED, OS_SYSVIEW and OS_CRASH_LOG add package dependencies. The package registers os_pkg_init at OS_SYSINIT_STAGE. Nordic startup, CMSIS, HAL, the board and libc remain separate packages.

| Architecture | Source files | Architecture headers |
|---|---|---|
| arc | — | `os/os_arch.h` |
| cortex_m0 | `m0/HAL_CM0.s`, `m0/SVC_Table.s`, `os_arch_arm.c`, `os_fault.c` | `os/os_arch.h` |
| cortex_m3 | `m3/HAL_CM3.s`, `m3/SVC_Table.s`, `os_arch_arm.c`, `os_fault.c` | `os/os_arch.h` |
| cortex_m33 | `m33/HAL_CM33.s`, `m33/SVC_Table.s`, `os_arch_arm.c`, `os_fault.c` | `os/os_arch.h` |
| cortex_m4 | `m4/HAL_CM4.s`, `m4/SVC_Table.s`, `os_arch_arm.c`, `os_fault.c` | `os/os_arch.h` |
| cortex_m7 | `m7/HAL_CM7.s`, `m7/SVC_Table.s`, `os_arch_arm.c`, `os_fault.c` | `os/os_arch.h` |
| pic32 | `asm/ctx.S`, `os_arch_pic32.c`, `os_fault.c`, `startup/cache-err-exception.S`, `startup/crt0.S`, `startup/simple-tlb-refill-exception.S`, `stubs/default_handlers.S`, `stubs/pic32_init_cache.S`, `stubs/pic32_init_tlb_ebi_sqi.S` | `os/cp0defs.h`, `os/os_arch.h`, `os/os_arch_defs.h` |
| rv32imac | `ctx.s`, `os_arch_rv32imac.c`, `os_fault.c` | `os/os_arch.h` |
| sim | `os_arch.c`, `os_arch_stack_frame.s` | `os/os_arch.h` |
| sim-armv7 | `os_arch.c`, `os_arch_stack_frame.s` | `os/os_arch.h` |

The following entries complement the four Cortex-M4 object records above. Source-level names can be conditional. The sim sources are compiled in the native targets. Other listed ports have source coverage only. Weak assembler directives can declare references or definitions.

| Other architecture source | External C definitions / assembler globals | Weak assembler directives |
|---|---|---|
| `arch/cortex_m0/m0/HAL_CM0.s` | `PendSV_Handler`, `SVC_Handler`, `SysTick_Handler`, `__aeabi_idiv0`, `__aeabi_ldiv0`, `__aeabi_unwind_cpp_pr0`, `os_arch_init_task_stack`, `os_default_irq_asm`, `os_set_env` | — |
| `arch/cortex_m0/m0/SVC_Table.s` | `SVC_Count`, `SVC_Table` | — |
| `arch/cortex_m0/os_arch_arm.c` | `os_arch_ctx_sw`, `os_arch_in_critical`, `os_arch_init`, `os_arch_os_init`, `os_arch_os_start`, `os_arch_restore_sr`, `os_arch_save_sr`, `os_arch_start`, `os_arch_task_stack_init`, `os_flags`, `timer_handler` | — |
| `arch/cortex_m0/os_fault.c` | `__assert_func`, `os_default_irq` | — |
| `arch/cortex_m3/m3/HAL_CM3.s` | `PendSV_Handler`, `SVC_Handler`, `SysTick_Handler`, `__aeabi_unwind_cpp_pr0`, `os_arch_init_task_stack`, `os_default_irq_asm`, `os_set_env` | — |
| `arch/cortex_m3/m3/SVC_Table.s` | `SVC_Count`, `SVC_Table` | — |
| `arch/cortex_m3/os_arch_arm.c` | `os_arch_ctx_sw`, `os_arch_in_critical`, `os_arch_init`, `os_arch_os_init`, `os_arch_os_start`, `os_arch_restore_sr`, `os_arch_save_sr`, `os_arch_start`, `os_arch_task_stack_init`, `os_flags`, `timer_handler` | — |
| `arch/cortex_m3/os_fault.c` | `__assert_func`, `os_default_irq` | — |
| `arch/cortex_m33/m33/HAL_CM33.s` | `PendSV_Handler`, `SVC_Handler`, `SysTick_Handler`, `__aeabi_unwind_cpp_pr0`, `os_arch_init_task_stack`, `os_default_irq_asm`, `os_set_env` | — |
| `arch/cortex_m33/m33/SVC_Table.s` | `SVC_Count`, `SVC_Table` | — |
| `arch/cortex_m33/os_arch_arm.c` | `os_arch_ctx_sw`, `os_arch_in_critical`, `os_arch_init`, `os_arch_os_init`, `os_arch_os_start`, `os_arch_restore_sr`, `os_arch_save_sr`, `os_arch_start`, `os_arch_task_stack_init`, `os_flags`, `timer_handler` | — |
| `arch/cortex_m33/os_fault.c` | `__assert_func`, `mtb_state_at_crash`, `os_default_irq` | — |
| `arch/cortex_m7/m7/HAL_CM7.s` | `PendSV_Handler`, `SVC_Handler`, `SysTick_Handler`, `__aeabi_unwind_cpp_pr0`, `os_arch_init_task_stack`, `os_default_irq_asm`, `os_set_env` | — |
| `arch/cortex_m7/m7/SVC_Table.s` | `SVC_Count`, `SVC_Table` | — |
| `arch/cortex_m7/os_arch_arm.c` | `os_arch_ctx_sw`, `os_arch_in_critical`, `os_arch_init`, `os_arch_os_init`, `os_arch_os_start`, `os_arch_restore_sr`, `os_arch_save_sr`, `os_arch_start`, `os_arch_task_stack_init`, `os_flags`, `timer_handler` | — |
| `arch/cortex_m7/os_fault.c` | `__assert_func`, `os_default_irq` | — |
| `arch/pic32/asm/ctx.S` | `_general_exception_context`, `get_global_pointer`, `isr_sw0` | — |
| `arch/pic32/os_arch_pic32.c` | `g_fpu_task`, `g_fpu_user`, `os_arch_ctx_sw`, `os_arch_in_critical`, `os_arch_init`, `os_arch_os_init`, `os_arch_os_start`, `os_arch_restore_sr`, `os_arch_save_sr`, `os_arch_start`, `os_arch_task_stack_init`, `os_flags` | — |
| `arch/pic32/os_fault.c` | `__assert_func` | — |
| `arch/pic32/startup/cache-err-exception.S` | `_cache_err_exception_context` | `__exception_handler_break` |
| `arch/pic32/startup/crt0.S` | `__crt0_exit`, `_reset`, `_startup` | `SystemInit`, `__exception_handler_break`, `_init` |
| `arch/pic32/startup/simple-tlb-refill-exception.S` | `_simple_tlb_refill_exception_context` | `__exception_handler_break` |
| `arch/pic32/stubs/default_handlers.S` | — | `_bootstrap_exception_handler`, `_cache_err_exception_handler`, `_nmi_handler`, `_on_bootstrap`, `_on_reset`, `_simple_tlb_refill_exception_handler` |
| `arch/pic32/stubs/pic32_init_cache.S` | `__pic32_dcache_linesize`, `__pic32_dcache_size`, `__pic32_dcache_ways`, `__pic32_icache_linesize`, `__pic32_icache_size`, `__pic32_icache_ways`, `__pic32_init_cache`, `__pic32_size_cache` | `__pic32_init_cache_data_base_addr`, `__pic32_init_cache_program_base_addr` |
| `arch/pic32/stubs/pic32_init_tlb_ebi_sqi.S` | `__pic32_tlb_init_ebi_sqi` | `__pic32_tlb_init_values_begin`, `__pic32_tlb_init_values_count`, `__pic32_tlb_init_values_end` |
| `arch/rv32imac/ctx.s` | `trap_entry` | — |
| `arch/rv32imac/os_arch_rv32imac.c` | `get_timer_freq`, `get_timer_value`, `mtime_hi`, `mtime_lo`, `os_arch_ctx_sw`, `os_arch_in_critical`, `os_arch_init`, `os_arch_os_init`, `os_arch_os_start`, `os_arch_restore_sr`, `os_arch_save_sr`, `os_arch_start`, `os_arch_task_return_handler`, `os_arch_task_stack_init`, `os_flags`, `set_mtimecmp`, `software_interrupt_handler`, `timer_handler` | — |
| `arch/rv32imac/os_fault.c` | `__assert_func`, `handle_trap`, `plic_default_isr` | — |
| `arch/sim-armv7/os_arch.c` | `__assert_func`, `os_arch_ctx_sw`, `os_arch_in_critical`, `os_arch_os_init`, `os_arch_os_start`, `os_arch_os_stop`, `os_arch_restore_sr`, `os_arch_save_sr`, `os_arch_task_stack_init`, `os_arch_task_start`, `os_tick_idle` | — |
| `arch/sim-armv7/os_arch_stack_frame.s` | `os_arch_frame_init` | — |
| `arch/sim/os_arch.c` | `__assert_func`, `os_arch_ctx_sw`, `os_arch_in_critical`, `os_arch_os_init`, `os_arch_os_start`, `os_arch_os_stop`, `os_arch_restore_sr`, `os_arch_save_sr`, `os_arch_task_stack_init`, `os_arch_task_start`, `os_tick_idle` | — |
| `arch/sim/os_arch_stack_frame.s` | `CNAME`, `_os_arch_frame_init` | — |

## Headers and tests

Architecture-neutral public/private header inventory and the number of source-level macros and inline definitions follow. Anonymous queue members are expanded for the selected target by bindgen. The JSON index retains header structures, fields and API signatures.

| Header | Macros | Inline bodies |
|---|---:|---:|
| `include/os/arch/common.h` | 8 | 0 |
| `include/os/endian.h` | 22 | 0 |
| `include/os/link_tables.h` | 12 | 0 |
| `include/os/mynewt.h` | 1 | 0 |
| `include/os/os.h` | 8 | 0 |
| `include/os/os_callout.h` | 1 | 1 |
| `include/os/os_cputime.h` | 6 | 4 |
| `include/os/os_dev.h` | 11 | 0 |
| `include/os/os_error.h` | 1 | 0 |
| `include/os/os_eventq.h` | 3 | 2 |
| `include/os/os_fault.h` | 3 | 0 |
| `include/os/os_heap.h` | 1 | 0 |
| `include/os/os_malloc.h` | 4 | 0 |
| `include/os/os_mbuf.h` | 12 | 2 |
| `include/os/os_mempool.h` | 7 | 0 |
| `include/os/os_mutex.h` | 1 | 1 |
| `include/os/os_sanity.h` | 2 | 0 |
| `include/os/os_sched.h` | 1 | 0 |
| `include/os/os_sem.h` | 1 | 1 |
| `include/os/os_task.h` | 10 | 0 |
| `include/os/os_time.h` | 15 | 2 |
| `include/os/os_trace_api.h` | 27 | 36 |
| `include/os/queue.h` | 1 | 0 |
| `include/os/util.h` | 7 | 0 |
| `src/os_priv.h` | 5 | 0 |

The native runner calls the mempool, mutex, sem, mbuf, msys, eventq, callout and time suites in that order. It uses signal and timer reset support between cases. The following are the actual source paths, including setup and private headers.

| Selftest file | Case or suite definitions |
|---|---|
| `include/os_test/os_test.h` | — |
| `pkg.yml` | — |
| `src/callout_test.c` | `os_callout_test_suite` |
| `src/callout_test.h` | — |
| `src/eventq_test.c` | `os_eventq_test_suite` |
| `src/eventq_test.h` | — |
| `src/mbuf_test.c` | `os_mbuf_test_suite` |
| `src/mbuf_test.h` | — |
| `src/mempool_test.c` | `os_mempool_test_suite` |
| `src/mempool_test.h` | — |
| `src/msys_test.c` | `os_msys_test_suite` |
| `src/msys_test.h` | — |
| `src/mutex_test.c` | `os_mutex_test_suite` |
| `src/mutex_test.h` | — |
| `src/os_test.c` | — |
| `src/os_test_priv.h` | — |
| `src/sem_test.c` | `os_sem_test_suite` |
| `src/sem_test.h` | — |
| `src/testcases/event_test_poll_0timo.c` | `event_test_poll_0timo` |
| `src/testcases/event_test_poll_single_sr.c` | `event_test_poll_single_sr` |
| `src/testcases/event_test_poll_sr.c` | `event_test_poll_sr` |
| `src/testcases/event_test_poll_timeout_sr.c` | `event_test_poll_timeout_sr` |
| `src/testcases/event_test_src.c` | `event_test_sr` |
| `src/testcases/ob_mbuf_test_adj.c` | `os_mbuf_test_adj` |
| `src/testcases/ob_mbuf_test_pullup.c` | `os_mbuf_test_pullup` |
| `src/testcases/os_callout_test.c` | `callout_test` |
| `src/testcases/os_callout_test_speak.c` | `callout_test_speak` |
| `src/testcases/os_callout_test_stop.c` | `callout_test_stop` |
| `src/testcases/os_mbuf_test_alloc.c` | `os_mbuf_test_alloc` |
| `src/testcases/os_mbuf_test_append.c` | `os_mbuf_test_append` |
| `src/testcases/os_mbuf_test_copydata.c` | `os_mbuf_test_copydata` |
| `src/testcases/os_mbuf_test_dup.c` | `os_mbuf_test_dup` |
| `src/testcases/os_mbuf_test_dup_pool.c` | `os_mbuf_test_dup_pool` |
| `src/testcases/os_mbuf_test_extend.c` | `os_mbuf_test_extend` |
| `src/testcases/os_mbuf_test_get_pkghdr.c` | `os_mbuf_test_get_pkthdr` |
| `src/testcases/os_mbuf_test_pack_chains.c` | `os_mbuf_test_pack_chains` |
| `src/testcases/os_mbuf_test_widen.c` | `os_mbuf_test_widen` |
| `src/testcases/os_mempool_test_case.c` | `os_mempool_test_case` |
| `src/testcases/os_mempool_test_ext_basic.c` | `os_mempool_test_ext_basic` |
| `src/testcases/os_mempool_test_ext_nested.c` | `os_mempool_test_ext_nested` |
| `src/testcases/os_msys_test_cases.c` | `os_msys_test_limit1`, `os_msys_test_limit2`, `os_msys_test_limit3`, `os_msys_test_alloc1` |
| `src/testcases/os_mutex_test_basic.c` | — |
| `src/testcases/os_mutex_test_case_1.c` | — |
| `src/testcases/os_mutex_test_case_2.c` | — |
| `src/testcases/os_sem_test_basic.c` | `os_sem_test_basic` |
| `src/testcases/os_sem_test_case_1.c` | `os_sem_test_case_1` |
| `src/testcases/os_sem_test_case_2.c` | `os_sem_test_case_2` |
| `src/testcases/os_sem_test_case_3.c` | `os_sem_test_case_3` |
| `src/testcases/os_sem_test_case_4.c` | `os_sem_test_case_4` |
| `src/testcases/os_time_test_change.c` | `os_time_test_change` |
| `src/time_test.c` | `os_time_test_suite` |
| `syscfg.yml` | — |
