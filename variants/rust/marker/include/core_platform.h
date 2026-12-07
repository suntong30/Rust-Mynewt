/* SPDX-License-Identifier: Apache-2.0 */
#ifndef RUST_MYNEWT_CORE_PLATFORM_H
#define RUST_MYNEWT_CORE_PLATFORM_H
#include "os/mynewt.h"

void rust_mynewt_rtt_init(void);
os_error_t rust_mynewt_arch_boot(void);
void rust_mynewt_sysinit_active(void);
void rust_mynewt_idle_trace(void);
void rust_mynewt_console_blocking(void);
void rust_mynewt_printf(const char *fmt, ...);
#if defined(__ARM_ARCH_7EM__)
void rust_mynewt_set_vector(int irq, uint32_t vector);
void rust_mynewt_set_priority(int irq, uint32_t priority);
void rust_mynewt_drop_irq_priority(unsigned index);
void rust_mynewt_pend_switch(void);
void rust_mynewt_trap_divzero(void);
void rust_mynewt_pend_nmi(void);
uint32_t rust_mynewt_fault_icsr(void);
uint32_t rust_mynewt_fault_hfsr(void);
uint32_t rust_mynewt_fault_cfsr(void);
uint32_t rust_mynewt_fault_bfar(void);
uint32_t rust_mynewt_fault_mmfar(void);
#endif
#endif
