/* SPDX-License-Identifier: Apache-2.0 */
#include "core_platform.h"
#include "hal/hal_bsp.h"
#include "hal/hal_os_tick.h"
#include "hal/hal_system.h"
#include "hal/hal_watchdog.h"
#include "sysdown/sysdown.h"
#include "os_priv.h"
#include <stdlib.h>
#if !MYNEWT_VAL(OS_SCHEDULING) || (!MYNEWT_VAL(BSP_NRF52840) && !MYNEWT_VAL(BSP_SIMULATED))
#error "M6 requires the single-core PCA10056 or native scheduling configuration"
#endif
#if defined(OS_CPUTIME_FREQ_PWR2) && MYNEWT_VAL(OS_CPUTIME_FREQ) == 32768 && MYNEWT_VAL(BSP_NRF52840) && MYNEWT_VAL(OS_CPUTIME_TIMER_NUM) == 5 && MYNEWT_VAL(TIMER_5)
#define RM_CPUTIME_RTC 1
#else
#define RM_CPUTIME_RTC 0
#endif
#if MYNEWT_VAL(OS_CPUTIME_FREQ) != 1000000 && !RM_CPUTIME_RTC
#error "Unsupported CPU timer: expected 1 MHz or PCA10056 RTC0 at 32768 Hz"
#endif
#if MYNEWT_VAL(OS_WATCHDOG_MONITOR) || MYNEWT_VAL(HARDFLOAT)
#error "The selected kernel requires soft float and no watchdog monitor"
#endif
#if MYNEWT_VAL(OS_COREDUMP) || MYNEWT_VAL(OS_CRASH_LOG) || MYNEWT_VAL(OS_CRASH_RESTORE_REGS) || MYNEWT_VAL(OS_ASSERT_CB) || MYNEWT_VAL(OS_COREDUMP_CB)
#error "M6 optional crash hooks are unsupported"
#endif
#if MYNEWT_VAL(WATCHDOG_INTERVAL) > 0 && MYNEWT_VAL(WATCHDOG_INTERVAL) - 200 < MYNEWT_VAL(SANITY_INTERVAL)
#error "Watchdog interval too close to sanity interval"
#endif

STAILQ_HEAD(rm_device_head, os_dev);
SLIST_HEAD(rm_sanity_head, os_sanity_check);
extern struct rm_sanity_head g_os_sanity_check_list;
extern struct os_mutex g_os_sanity_check_mu;
extern struct os_task g_os_main_task;
extern uint32_t g_os_idle_ctr;
void os_idle_task(void *);
void os_pkg_init(void);
enum {
    RUST_MYNEWT_OS_DEV_INIT_PRIMARY = OS_DEV_INIT_PRIMARY,
    RUST_MYNEWT_OS_DEV_INIT_SECONDARY = OS_DEV_INIT_SECONDARY,
    RUST_MYNEWT_OS_DEV_INIT_KERNEL = OS_DEV_INIT_KERNEL,
    RUST_MYNEWT_OS_DEV_F_STATUS_OPEN = OS_DEV_F_STATUS_OPEN,
    RUST_MYNEWT_OS_DEV_F_STATUS_SUSPENDED = OS_DEV_F_STATUS_SUSPENDED,
    RUST_MYNEWT_OS_DEV_F_STATUS_READY = OS_DEV_F_STATUS_READY,
    RUST_MYNEWT_OS_DEV_F_INIT_CRITICAL = OS_DEV_F_INIT_CRITICAL,
    RUST_MYNEWT_IDLE_WORDS = OS_STACK_ALIGN(OS_IDLE_STACK_SIZE),
    RUST_MYNEWT_MAIN_WORDS = OS_STACK_ALIGN(OS_MAIN_STACK_SIZE),
    RUST_MYNEWT_IDLE_PRIO = OS_IDLE_PRIO, RUST_MYNEWT_MAIN_PRIO = OS_MAIN_TASK_PRIO,
    RUST_MYNEWT_MAIN_MS = MYNEWT_VAL(OS_MAIN_TASK_SANITY_ITVL_MS),
    RUST_MYNEWT_IDLE_MIN = (uint64_t)MYNEWT_VAL(OS_IDLE_TICKLESS_MS_MIN) * OS_TICKS_PER_SEC / 1000,
    RUST_MYNEWT_IDLE_MAX = (uint64_t)MYNEWT_VAL(OS_IDLE_TICKLESS_MS_MAX) * OS_TICKS_PER_SEC / 1000,
    RUST_MYNEWT_SANITY_TICKS = MYNEWT_VAL(SANITY_INTERVAL) * OS_TICKS_PER_SEC / 1000,
    RUST_MYNEWT_WATCHDOG = MYNEWT_VAL(WATCHDOG_INTERVAL),
    RUST_MYNEWT_TIMER = MYNEWT_VAL(OS_CPUTIME_TIMER_NUM),
    RUST_MYNEWT_CPUTIME_HZ = MYNEWT_VAL(OS_CPUTIME_FREQ),
    RUST_MYNEWT_CPUTIME_RTC = RM_CPUTIME_RTC,
    RUST_MYNEWT_STACKTRACE = MYNEWT_VAL(OS_CRASH_STACKTRACE),
    RUST_MYNEWT_SYS_OK = SYS_EOK, RUST_MYNEWT_SYS_TIMEOUT = SYS_ETIMEOUT,
    RUST_MYNEWT_SYS_BUSY = SYS_EBUSY, RUST_MYNEWT_SYS_UNKNOWN = SYS_EUNKNOWN
};
#if defined(__ARM_ARCH_7EM__)
#include "mcu/cmsis_nvic.h"
#include "m6-private.h"
void os_default_irq(struct trap_frame *);
void timer_handler(void);
void SVC_Handler(void);
void PendSV_Handler(void);
void SysTick_Handler(void);
extern uint32_t os_flags;
enum {
    RUST_MYNEWT_IRQ_BITS = __NVIC_PRIO_BITS,
    RUST_MYNEWT_PRIORITY_BYTES = sizeof(NVIC->IP),
    RUST_MYNEWT_USER_IRQ = NVIC_USER_IRQ_OFFSET,
    RUST_MYNEWT_VECTORS = NVIC_NUM_VECTORS,
    RUST_MYNEWT_SVC = SVCall_IRQn, RUST_MYNEWT_PENDSV = PendSV_IRQn, RUST_MYNEWT_SYSTICK = SysTick_IRQn,
    RUST_MYNEWT_ACTIVE_MASK = SCB_ICSR_VECTACTIVE_Msk,
    RUST_MYNEWT_RUN_PRIV = OS_RUN_PRIV,
#if MCU_CRITICAL_BASEPRI
    RUST_MYNEWT_BASEPRI = MCU_CRITICAL_BASEPRI << (8 - __NVIC_PRIO_BITS)
#else
    RUST_MYNEWT_BASEPRI = 0
#endif
};
#endif
