/* SPDX-License-Identifier: Apache-2.0 */
#include <stdint.h>
#include <errno.h>
#include <stdlib.h>
#include <string.h>
#include "os/mynewt.h"
#include "sysinit/sysinit.h"
#include "hal/hal_system.h"
#if MYNEWT_VAL(BSP_SIMULATED)
#include <stdio.h>
#else
#include "mcu/cmsis_nvic.h"
extern void SVC_Handler(void), PendSV_Handler(void), SysTick_Handler(void);
extern uint32_t core_saved_registers(void);
#endif
extern struct os_task g_idle_task, g_os_main_task;
extern uint32_t g_os_idle_ctr;
#if MYNEWT_VAL(OS_CRASH_STACKTRACE)
extern void os_stacktrace(uintptr_t);
#endif
volatile uint32_t core_line, core_pass, core_irq, core_mode, core_reset, core_mask, core_nested, core_registers, core_devices;
static void fail(unsigned line) {
    core_line = line;
#if MYNEWT_VAL(BSP_SIMULATED)
    fprintf(stderr, "core check failed at %u\n", line);
    abort();
#else
    while (1) {}
#endif
}
#define CHECK(x) do { if (!(x)) fail(__LINE__); } while (0)

/* Inject only the HAL counter for boundary cases, preserving the real timer IRQ below. */
static volatile unsigned script_reads;
static uint32_t script_counter, scripted_deadline;
uint32_t __real_hal_timer_read(int);
uint32_t __wrap_hal_timer_read(int n) {
    if (script_reads) { ++script_reads; return script_counter++; }
    return __real_hal_timer_read(n);
}
int __real_hal_timer_start_at(struct hal_timer *, uint32_t);
int __wrap_hal_timer_start_at(struct hal_timer *timer, uint32_t at) {
    if (script_reads) { scripted_deadline = at; return -23; }
    return __real_hal_timer_start_at(timer, at);
}
static int reboot_reason;
int __wrap_sysdown(int reason) { reboot_reason = reason; return 0; }
void __real_hal_system_reset(void) __attribute__((noreturn));
void __wrap_hal_system_reset(void) {
#if !MYNEWT_VAL(BSP_SIMULATED)
    if (core_mode) {
        core_mask = __get_PRIMASK();
        core_reset = 0x100 + __get_IPSR();
        while (1) {}
    }
#endif
    __real_hal_system_reset();
}

static struct os_sanity_check checks[2];
static unsigned seq, count;
static int sanity(struct os_sanity_check *sc, void *arg) {
    unsigned index = (uintptr_t)arg;
    CHECK(sc == &checks[index]);
    seq = seq * 10 + index + 1;
    ++count;
    CHECK(os_sanity_check_reset(sc) == 0); /* same-task recursive mutex */
    return index ? -1 : 0;
}
static void sanity_checks(void) {
    os_sr_t sr;
    OS_ENTER_CRITICAL(sr);
    for (unsigned i = 0; i < 2; ++i) {
        CHECK(os_sanity_check_init(&checks[i]) == 0);
        checks[i].sc_func = sanity;
        checks[i].sc_arg = (void *)(uintptr_t)i;
        checks[i].sc_checkin_itvl = 99;
        CHECK(os_sanity_check_register(&checks[i]) == 0);
    }
    CHECK(os_sanity_task_checkin(NULL) == 0);
    CHECK(os_sanity_task_checkin(&g_os_main_task) == 0);
    os_sanity_run();
    CHECK(count == 2 && seq == 21);
    checks[1].sc_func = NULL;
    checks[1].sc_checkin_itvl = 3;
    checks[1].sc_checkin_last = os_time_get() - 3;
    os_sanity_run(); /* equality is still in time */
#if MYNEWT_VAL(BSP_SIMULATED)
    if (getenv("RUST_MYNEWT_SANITY_EXPIRE")) {
        --checks[1].sc_checkin_last;
        puts("testing expired sanity check"); fflush(stdout);
        os_sanity_run();
        fail(__LINE__);
    }
#endif
    checks[1].sc_func = sanity;
    OS_EXIT_CRITICAL(sr);
}

static struct os_dev devices[4];
static unsigned init_order, visits, suspends, resumes;
static int open_dev(struct os_dev *d, uint32_t t, void *arg) { return t == 17 && arg == d ? 0 : -7; }
static int suspend_dev(struct os_dev *d, os_time_t t, int force) { ++suspends; return (t == 21 && force) ? 0 : -13; }
static int resume_dev(struct os_dev *d) { ++resumes; return 0; }
static int init_dev(struct os_dev *d, void *arg) {
    unsigned id = (uintptr_t)arg;
    CHECK(d == &devices[id]); init_order = init_order * 10 + id + 1;
    if (id == 3) { d->od_flags |= OS_DEV_F_INIT_CRITICAL; return -12; }
    d->od_handlers.od_open = open_dev; d->od_handlers.od_suspend = suspend_dev; d->od_handlers.od_resume = resume_dev;
    return 0;
}
static int visit(struct os_dev *d, void *arg) {
    if (d == arg) { ++visits; return 1; }
    return 0;
}
static void device_checks(void) {
    os_dev_reset(); /* dedicated test image, existing BSP storage stays valid */
    for (unsigned i = 0; i < 3; ++i) {
        static const char *names[] = {"zero","one","two"};
        CHECK(os_dev_create(&devices[i],names[i],9,i == 2 ? 1 : 2,init_dev,(void *)(uintptr_t)i) == 0);
    }
    CHECK(init_order == 0 && os_dev_open("one",17,&devices[1]) == NULL);
    CHECK(os_dev_initialize_all(9) == 0 && init_order == 312);
    CHECK(os_dev_lookup("two") == &devices[2] && !os_dev_lookup("absent"));
    os_dev_walk(visit,&devices[0]); CHECK(visits == 1);
    CHECK(os_dev_resume(&devices[1]) == OS_EINVAL && os_dev_close(NULL) == OS_EINVAL);
    CHECK(!os_dev_open("one",0,NULL));
    CHECK(os_dev_open("one",17,&devices[1]) == &devices[1]);
    CHECK(os_dev_open("one",17,&devices[1]) == &devices[1] && devices[1].od_open_ref == 2);
    CHECK(os_dev_suspend(&devices[1],0,0) == -13);
    CHECK(os_dev_suspend_all(21,1) == OS_ERROR && suspends == 2);
    CHECK(os_dev_suspend(&devices[1],21,1) == 0 && suspends == 2);
    CHECK(os_dev_resume_all() == OS_EINVAL && resumes == 0);
    CHECK(os_dev_resume(&devices[1]) == 0 && resumes == 1);
    CHECK(os_dev_close(&devices[1]) == 0 && devices[1].od_open_ref == 1);
    CHECK(os_dev_close(&devices[1]) == 0 && devices[1].od_flags == OS_DEV_F_STATUS_READY);
    CHECK(os_dev_create(&devices[3],"critical",9,9,init_dev,(void *)3) == -12);
    core_devices = init_order; CHECK(core_devices == 3124);
}

static void buffers(void) {
    uint8_t raw[14] = {0}, *p = raw + 1;
    const uint64_t v = UINT64_C(0x0807060504030201);
#define CHECK_WORD(bits,type,mask) do { \
    put_le##bits(p,(type)v); CHECK(p[0] == 1 && p[(bits)/8-1] == (bits)/8 && get_le##bits(p) == (v & (mask))); \
    put_be##bits(p,(type)v); CHECK(p[0] == (bits)/8 && p[(bits)/8-1] == 1 && get_be##bits(p) == (v & (mask))); \
} while (0)
    CHECK_WORD(16,uint16_t,0xffff); CHECK_WORD(24,uint32_t,0xffffff);
    CHECK_WORD(32,uint32_t,UINT32_MAX); CHECK_WORD(64,uint64_t,UINT64_MAX);
    swap_in_place(p,8); CHECK(get_le64(p) == v);
    swap_buf(p+1,p,4); CHECK(p[1]==2 && p[2]==3 && p[3]==2 && p[4]==1);
    swap_in_place(NULL,0); swap_buf(NULL,NULL,-1);
    void *a = os_malloc(31); CHECK(a);
    memset(a,0x5a,31);
    void *b = os_realloc(a,89); CHECK(b && ((uint8_t *)b)[30] == 0x5a);
    os_free(b); os_free(NULL);
    static const int map[] = {SYS_EOK,SYS_ENOMEM,SYS_EINVAL,SYS_EINVAL,SYS_EUNKNOWN,SYS_EUNKNOWN,
        SYS_ETIMEOUT,SYS_EUNKNOWN,SYS_EUNKNOWN,SYS_EUNKNOWN,SYS_ENOENT,SYS_EBUSY,SYS_EUNKNOWN};
    for (unsigned i=0;i<sizeof(map)/sizeof(map[0]);++i) CHECK(os_error_to_sys((os_error_t)i) == map[i]);
}
static struct hal_timer timer;
static volatile unsigned fires;
static void fired(void *p) {
    CHECK(p == &timer); ++fires;
#if !MYNEWT_VAL(BSP_SIMULATED)
    core_irq = __get_IPSR(); CHECK(os_arch_os_init() == OS_ERR_IN_ISR);
#endif
}
static void clocks(void) {
    /* BSP configured the timer at boot. Native accepts a second config,
     * while the nRF52 driver rejects an already enabled peripheral. */
#if MYNEWT_VAL(BSP_SIMULATED)
    CHECK(os_cputime_init(1000000) == 0);
#else
    CHECK(os_cputime_init(1000000) == EINVAL);
#endif
    CHECK(os_cputime_nsecs_to_ticks(1001)==2 && os_cputime_nsecs_to_ticks(UINT32_MAX)==0);
    CHECK(os_cputime_ticks_to_nsecs(UINT32_MAX)==UINT32_MAX-999);
    CHECK(os_cputime_usecs_to_ticks(17)==17 && os_cputime_ticks_to_usecs(19)==19);
    os_cputime_timer_init(&timer,fired,&timer);
    os_sr_t sr; OS_ENTER_CRITICAL(sr);
    script_counter=UINT32_MAX-1; script_reads=1;
    os_cputime_delay_ticks(4); CHECK(script_counter==3 && script_reads==6);
    script_counter=UINT32_MAX; CHECK(os_cputime_timer_relative(&timer,3)==-23 && scripted_deadline==2);
    script_reads=0; OS_EXIT_CRITICAL(sr);
    os_cputime_delay_nsecs(1110); os_cputime_delay_usecs(3);
    CHECK(os_cputime_timer_relative(&timer,20000)==0); os_cputime_timer_stop(&timer);
    CHECK(os_cputime_timer_start(&timer,os_cputime_get32()+3000)==0);
    os_time_delay(OS_TICKS_PER_SEC/10+2);
    CHECK(fires == 1);
}
#if !MYNEWT_VAL(BSP_SIMULATED)
static void high_irq(void) {
    CHECK(__get_IPSR() == 16 + EGU1_SWI1_IRQn && core_nested == 12);
    core_nested = 123;
}
static void low_irq(void) {
    os_sr_t sr;
    CHECK(__get_IPSR() == 16 + EGU0_SWI0_IRQn);
    core_nested = 1;
    OS_ENTER_CRITICAL(sr);
    NVIC_SetPendingIRQ(EGU1_SWI1_IRQn);
    __DSB(); __ISB();
    CHECK(core_nested == 1);
    core_nested = 12;
    OS_EXIT_CRITICAL(sr);
    __DSB(); __ISB();
    CHECK(core_nested == 123);
    core_nested = 1234;
}
static void nested_irqs(void) {
    uint32_t low = NVIC_GetVector(EGU0_SWI0_IRQn), high = NVIC_GetVector(EGU1_SWI1_IRQn);
    uint32_t low_prio = NVIC_GetPriority(EGU0_SWI0_IRQn), high_prio = NVIC_GetPriority(EGU1_SWI1_IRQn);
    NVIC_SetVector(EGU0_SWI0_IRQn,(uintptr_t)low_irq);
    NVIC_SetVector(EGU1_SWI1_IRQn,(uintptr_t)high_irq);
    NVIC_SetPriority(EGU0_SWI0_IRQn,3); NVIC_SetPriority(EGU1_SWI1_IRQn,2);
    NVIC_EnableIRQ(EGU1_SWI1_IRQn); NVIC_EnableIRQ(EGU0_SWI0_IRQn);
    NVIC_SetPendingIRQ(EGU0_SWI0_IRQn);
    __DSB(); __ISB();
    CHECK(core_nested == 1234);
    NVIC_DisableIRQ(EGU0_SWI0_IRQn); NVIC_DisableIRQ(EGU1_SWI1_IRQn);
    NVIC_SetVector(EGU0_SWI0_IRQn,low); NVIC_SetVector(EGU1_SWI1_IRQn,high);
    NVIC_SetPriority(EGU0_SWI0_IRQn,low_prio); NVIC_SetPriority(EGU1_SWI1_IRQn,high_prio);
}
static void stack_entry(void *arg) { fail(__LINE__); }
static void cortex(void) {
    static struct os_task t;
    OS_TASK_STACK_DEFINE(stack,64);
    t.t_func=stack_entry; t.t_arg=&t;
    os_stack_t *top=stack + sizeof(stack)/sizeof(stack[0]);
    os_stack_t *saved=os_arch_task_stack_init(&t,top,sizeof(stack)/sizeof(stack[0]));
    CHECK(top-saved==16 && ((uintptr_t)saved & 7)==0 && saved[8]==(uintptr_t)&t);
    CHECK(saved[9]==0 && saved[10]==0 && saved[11]==0 && saved[12]==0);
    CHECK((saved[13]&1) && saved[14]==(uintptr_t)stack_entry && saved[15]==0x01000000);
    CHECK((__get_CONTROL()&3)==2 && !__get_IPSR());
    CHECK(NVIC_GetVector(SVCall_IRQn)==(uintptr_t)SVC_Handler && NVIC_GetPriority(SVCall_IRQn)==1);
    CHECK(NVIC_GetVector(PendSV_IRQn)==(uintptr_t)PendSV_Handler && NVIC_GetPriority(PendSV_IRQn)==7);
    CHECK(NVIC_GetVector(SysTick_IRQn)==(uintptr_t)SysTick_Handler && (SCB->CCR & SCB_CCR_DIV_0_TRP_Msk));
    core_registers=core_saved_registers(); CHECK(core_registers);
    nested_irqs();
#if MYNEWT_VAL(OS_CRASH_STACKTRACE)
    os_stacktrace((uintptr_t)&saved);
#endif
}
#endif
int mynewt_main(int argc, char **argv) {
    sysinit();
    CHECK(os_started() && os_sched_get_current_task()==&g_os_main_task);
    CHECK(!strcmp(g_idle_task.t_name,"idle") && !strcmp(g_os_main_task.t_name,"main"));
    os_sr_t s0,s1;
    CHECK(!os_arch_in_critical());
    OS_ENTER_CRITICAL(s0); CHECK(os_arch_in_critical());
    OS_ENTER_CRITICAL(s1); OS_EXIT_CRITICAL(s1); CHECK(os_arch_in_critical());
    OS_EXIT_CRITICAL(s0); CHECK(!os_arch_in_critical());
    sanity_checks(); buffers(); clocks();
#if !MYNEWT_VAL(BSP_SIMULATED)
    cortex(); CHECK(core_irq==24);
#endif
    device_checks();
    os_reboot(23); CHECK(reboot_reason==23 && g_os_idle_ctr>0);
    core_pass=1;
#if MYNEWT_VAL(BSP_SIMULATED)
    puts("core-check PASS"); exit(0);
#else
    for (;;) {
        if (core_mode==1) os_system_reset();
        if (core_mode==2) __assert_func(__FILE__,__LINE__,NULL,"M6 fault path");
        if (core_mode==3) {
            CHECK(NVIC_GetVector(EGU2_SWI2_IRQn) == (uintptr_t)os_default_irq_asm);
            NVIC_SetPendingIRQ(EGU2_SWI2_IRQn);
            NVIC_EnableIRQ(EGU2_SWI2_IRQn);
        }
        os_time_delay(1);
    }
#endif
}
