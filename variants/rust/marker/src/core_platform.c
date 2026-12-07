/* SPDX-License-Identifier: Apache-2.0 */
/* Adapters for header-only APIs, typed CMSIS registers and C varargs. */
#include <stdarg.h>
#include "core_platform.h"
#include "console/console.h"
#include "sysinit/sysinit.h"
#if MYNEWT_VAL(RTT)
#include "rtt/SEGGER_RTT.h"
#endif

void rust_mynewt_rtt_init(void)
{
#if MYNEWT_VAL(RTT)
    memset(&_SEGGER_RTT, 0, sizeof(_SEGGER_RTT));
    SEGGER_RTT_Init();
#endif
}
/* Keep the platform boot call interposable through the existing Newt linker ABI. */
os_error_t rust_mynewt_arch_boot(void) { return os_arch_os_init(); }
void rust_mynewt_sysinit_active(void) { SYSINIT_ASSERT_ACTIVE(); }
void rust_mynewt_idle_trace(void) { os_trace_idle(); }
void rust_mynewt_console_blocking(void) { console_blocking_mode(); }
void rust_mynewt_printf(const char *fmt, ...)
{
    va_list args;
    va_start(args, fmt);
    console_vprintf(fmt, args);
    va_end(args);
}
#if defined(__ARM_ARCH_7EM__)
#include "mcu/cmsis_nvic.h"
void rust_mynewt_set_vector(int irq, uint32_t vector) { NVIC_SetVector((IRQn_Type)irq, vector); }
void rust_mynewt_set_priority(int irq, uint32_t priority) { NVIC_SetPriority((IRQn_Type)irq, priority); }
void rust_mynewt_drop_irq_priority(unsigned index) { NVIC->IP[index] = 0xff; }
void rust_mynewt_pend_switch(void) { SCB->ICSR = SCB_ICSR_PENDSVSET_Msk; }
void rust_mynewt_trap_divzero(void) { SCB->CCR |= SCB_CCR_DIV_0_TRP_Msk; }
void rust_mynewt_pend_nmi(void) { SCB->ICSR = SCB_ICSR_NMIPENDSET_Msk; __ISB(); }
uint32_t rust_mynewt_fault_icsr(void) { return SCB->ICSR; }
uint32_t rust_mynewt_fault_hfsr(void) { return SCB->HFSR; }
uint32_t rust_mynewt_fault_cfsr(void) { return SCB->CFSR; }
uint32_t rust_mynewt_fault_bfar(void) { return SCB->BFAR; }
uint32_t rust_mynewt_fault_mmfar(void) { return SCB->MMFAR; }
#endif
