// SPDX-License-Identifier: Apache-2.0
//! The selected HAL counter wraps independently of the OS tick clock.
use crate::{ffi as c, init::check, tick_delta};
use core::ffi::{c_int, c_void};
signature!(os_cputime_init, (u32) -> c_int);
signature!(os_cputime_get32, () -> u32);
signature!(os_cputime_delay_ticks, (u32) -> ());
signature!(os_cputime_delay_usecs, (u32) -> ());
#[cfg(not(mynewt_cputime_rtc))]
signature!(os_cputime_delay_nsecs, (u32) -> ());
#[cfg(not(mynewt_cputime_rtc))]
signature!(os_cputime_nsecs_to_ticks, (u32) -> u32);
#[cfg(not(mynewt_cputime_rtc))]
signature!(os_cputime_ticks_to_nsecs, (u32) -> u32);
#[cfg(mynewt_cputime_rtc)]
signature!(os_cputime_usecs_to_ticks, (u32) -> u32);
#[cfg(mynewt_cputime_rtc)]
signature!(os_cputime_ticks_to_usecs, (u32) -> u32);
signature!(os_cputime_timer_init, (*mut c::hal_timer, c::hal_timer_cb, *mut c_void) -> ());
signature!(os_cputime_timer_relative, (*mut c::hal_timer, u32) -> c_int);
signature!(os_cputime_timer_start, (*mut c::hal_timer, u32) -> c_int);
signature!(os_cputime_timer_stop, (*mut c::hal_timer) -> ());

#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_cputime_init(hz: u32) -> c_int {
    // SAFETY: Initialization selects the actual syscfg HAL instance.
    unsafe { c::hal_timer_config(c::RUST_MYNEWT_TIMER as c_int, hz) }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_cputime_get32() -> u32 {
    // SAFETY: The HAL implements the live hardware counter read.
    unsafe { c::hal_timer_read(c::RUST_MYNEWT_TIMER as c_int) }
}
#[cfg(not(mynewt_cputime_rtc))]
#[unsafe(no_mangle)]
pub extern "C" fn os_cputime_nsecs_to_ticks(ns: u32) -> u32 {
    ns.wrapping_add(999) / 1000
}
#[cfg(not(mynewt_cputime_rtc))]
#[unsafe(no_mangle)]
pub extern "C" fn os_cputime_ticks_to_nsecs(ticks: u32) -> u32 {
    ticks.wrapping_mul(1000)
}

// The 1 MHz C header inlines this identity. The RTC header exports a function.
#[cfg(not(mynewt_cputime_rtc))]
fn os_cputime_usecs_to_ticks(us: u32) -> u32 {
    us
}
#[cfg(mynewt_cputime_rtc)]
#[unsafe(no_mangle)]
pub extern "C" fn os_cputime_usecs_to_ticks(us: u32) -> u32 {
    // Preserve the upstream Q32 truncation *before* multiplication by us.
    const SCALE: u64 = ((1u64 << 32) * c::RUST_MYNEWT_CPUTIME_HZ as u64) / 1_000_000;
    ((SCALE * u64::from(us)) >> 32) as u32
}
#[cfg(mynewt_cputime_rtc)]
#[unsafe(no_mangle)]
pub extern "C" fn os_cputime_ticks_to_usecs(ticks: u32) -> u32 {
    const SHIFT: u32 = (c::RUST_MYNEWT_CPUTIME_HZ as u32).trailing_zeros() - 6;
    let whole = (ticks >> SHIFT).wrapping_mul(15_625);
    let fraction = ((ticks & ((1 << SHIFT) - 1)) * 15_625) >> SHIFT;
    whole.wrapping_add(fraction)
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_cputime_delay_ticks(ticks: u32) {
    // SAFETY: Poll the changing HAL counter each iteration, matching signed half-range arithmetic.
    unsafe {
        let end = os_cputime_get32().wrapping_add(ticks);
        while tick_delta(os_cputime_get32(), end) < 0 {}
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_cputime_delay_usecs(us: u32) {
    // SAFETY: The configured HAL counter remains live during the wait.
    unsafe {
        os_cputime_delay_ticks(os_cputime_usecs_to_ticks(us));
    }
}
#[cfg(not(mynewt_cputime_rtc))]
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_cputime_delay_nsecs(ns: u32) {
    // SAFETY: Uses the same shared counter and upstream conversion.
    unsafe {
        os_cputime_delay_ticks(os_cputime_nsecs_to_ticks(ns));
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_cputime_timer_init(
    timer: *mut c::hal_timer,
    callback: c::hal_timer_cb,
    arg: *mut c_void,
) {
    // SAFETY: Caller keeps timer, callback and argument valid until HAL stops delivery.
    unsafe {
        check(!timer.is_null() && callback.is_some());
        c::hal_timer_set_cb(c::RUST_MYNEWT_TIMER as c_int, timer, callback, arg);
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_cputime_timer_start(timer: *mut c::hal_timer, at: u32) -> c_int {
    // SAFETY: The HAL owns timer linkage from successful start to expiry or stop.
    unsafe { c::hal_timer_start_at(timer, at) }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_cputime_timer_relative(timer: *mut c::hal_timer, us: u32) -> c_int {
    // SAFETY: Timer was initialized in place. Absolute time uses 32-bit wrap.
    unsafe {
        check(!timer.is_null());
        os_cputime_timer_start(timer, os_cputime_get32().wrapping_add(os_cputime_usecs_to_ticks(us)))
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_cputime_timer_stop(timer: *mut c::hal_timer) {
    // SAFETY: The initialized timer remains live during cancellation.
    unsafe {
        c::hal_timer_stop(timer);
    }
}
