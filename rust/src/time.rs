// SPDX-License-Identifier: Apache-2.0
//! Apache Mynewt tick clock, wall clock and listener registry.
use crate::ffi as c;
use c::{os_time_change_info, os_time_change_listener, os_time_t, os_timeval, os_timezone};
use core::ffi::c_int;
use core::ptr::{copy, null_mut, read_volatile, write_volatile};

signature!(os_time_get, () -> os_time_t);
signature!(os_time_advance, (c_int) -> ());
signature!(os_time_delay, (os_time_t) -> ());
signature!(os_time_change_listen, (*mut os_time_change_listener) -> ());
signature!(os_time_change_remove, (*const os_time_change_listener) -> c_int);
signature!(os_settimeofday, (*mut os_timeval, *mut os_timezone) -> c_int);
signature!(os_gettimeofday, (*mut os_timeval, *mut os_timezone) -> c_int);
signature!(os_time_is_set, () -> bool);
signature!(os_get_uptime, (*mut os_timeval) -> ());
signature!(os_get_uptime_usec, () -> i64);
signature!(os_time_ms_to_ticks, (u32, *mut os_time_t) -> c_int);
signature!(os_time_ticks_to_ms, (os_time_t, *mut u32) -> c_int);

const HZ: u32 = c::RUST_MYNEWT_TICKS as u32;
const ZERO: os_timeval = os_timeval {
    tv_sec: 0,
    tv_usec: 0,
};
#[unsafe(no_mangle)]
pub static mut g_os_time: os_time_t = 0;
static mut BASE_TICK: os_time_t = 0;
static mut UPTIME: os_timeval = ZERO;
static mut UTC: os_timeval = ZERO;
static mut ZONE: os_timezone = os_timezone {
    tz_minuteswest: 0,
    tz_dsttime: 0,
};

// The private C STAILQ head initially points its tail at its own first slot.
static mut FIRST: *mut os_time_change_listener = null_mut();
static mut LAST: *mut *mut os_time_change_listener = &raw mut FIRST;

#[inline]
fn after_delta(sec: i64, usec: i32, ticks: u32) -> os_timeval {
    let mut seconds = sec.wrapping_add(i64::from(ticks / HZ));
    // Mynewt truncates microseconds per tick before multiplication.
    let mut micros = usec.wrapping_add(((ticks % HZ) * (1_000_000 / HZ)) as i32);
    if micros >= 1_000_000 {
        seconds = seconds.wrapping_add(1);
        micros -= 1_000_000;
    }
    os_timeval {
        tv_sec: seconds,
        tv_usec: micros,
    }
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_time_get() -> os_time_t {
    // SAFETY: A naturally aligned word shared with the C interrupt/assembly port.
    unsafe { read_volatile(&raw const g_os_time) }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_time_advance(ticks: c_int) {
    // SAFETY: Before start the port serializes this counter. Afterwards mask
    // interrupts around the clock bases, release before any callback or reschedule.
    unsafe {
        if c::RUST_MYNEWT_SCHEDULING == 0 {
            write_volatile(&raw mut g_os_time, os_time_get().wrapping_add(ticks as u32));
            return;
        }
        if ticks <= 0 {
            if ticks < 0 && c::RUST_MYNEWT_ASSERTIONS != 0 {
                c::rust_mynewt_kernel_assert_failed();
            }
            return;
        }
        if c::os_started() == 0 {
            write_volatile(&raw mut g_os_time, os_time_get().wrapping_add(ticks as u32));
            return;
        }
        let sr = c::os_arch_save_sr();
        let prev = os_time_get();
        let now = prev.wrapping_add(ticks as u32);
        write_volatile(&raw mut g_os_time, now);
        if (prev ^ now) >> 31 != 0 {
            let delta = now.wrapping_sub(BASE_TICK);
            UPTIME = after_delta(UPTIME.tv_sec, UPTIME.tv_usec, delta);
            UTC = after_delta(UTC.tv_sec, UTC.tv_usec, delta);
            BASE_TICK = now;
        }
        c::os_arch_restore_sr(sr);
        c::os_callout_tick();
        c::os_sched_os_timer_exp();
        c::os_sched(null_mut());
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_time_delay(ticks: os_time_t) {
    // SAFETY: Get the caller's task while masked and restore the previous
    // mask before asking the upstream architecture to switch context.
    if c::RUST_MYNEWT_SCHEDULING != 0 && ticks != 0 {
        unsafe {
            let sr = c::os_arch_save_sr();
            c::os_sched_sleep(c::os_sched_get_current_task(), ticks);
            c::os_arch_restore_sr(sr);
            c::os_sched(null_mut());
        }
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_time_change_listen(listener: *mut os_time_change_listener) {
    // SAFETY: Caller serializes registration and supplies a stable, live callback
    // node. Like the C API this registry does not acquire an IRQ mask of its own.
    unsafe {
        if c::RUST_MYNEWT_TIME_DEBUG != 0 && c::RUST_MYNEWT_ASSERTIONS != 0 {
            if (*listener).tcl_fn.is_none() {
                c::rust_mynewt_kernel_assert_failed();
            }
            let mut cur = FIRST;
            while !cur.is_null() {
                if cur == listener {
                    c::rust_mynewt_kernel_assert_failed();
                }
                cur = (*cur).tcl_next.stqe_next;
            }
        }
        (*listener).tcl_next.stqe_next = null_mut();
        *LAST = listener;
        LAST = &raw mut (*listener).tcl_next.stqe_next;
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_time_change_remove(listener: *const os_time_change_listener) -> c_int {
    // SAFETY: The registered chain is live and serialized by the caller.
    // Only REMOVE_HEAD repairs the empty tail at this SHA. Its non-head
    // branch splices the predecessor and deliberately leaves LAST untouched.
    unsafe {
        let mut slot = &raw mut FIRST;
        while !(*slot).is_null() {
            let cur = *slot;
            if core::ptr::eq(cur, listener) {
                *slot = (*cur).tcl_next.stqe_next;
                if slot == &raw mut FIRST && (*slot).is_null() {
                    LAST = slot;
                }
                return 0;
            }
            slot = &raw mut (*cur).tcl_next.stqe_next;
        }
    }
    c::RUST_MYNEWT_ENOENT as c_int
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_time_is_set() -> bool {
    // SAFETY: Match the C snapshot; notification reads this value under its IRQ mask.
    unsafe { read_volatile(&raw const UTC.tv_sec) > 0 }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_settimeofday(tv: *mut os_timeval, tz: *mut os_timezone) -> c_int {
    // SAFETY: Non-null inputs remain live across synchronous callbacks. The
    // previous-value pointers are into the live bases, exactly as in C; do not
    // substitute local copies. No reference is held across listener calls.
    unsafe {
        let sr = c::os_arch_save_sr();
        if tv.is_null() && tz.is_null() {
            c::os_arch_restore_sr(sr);
            return 0;
        }
        let info = os_time_change_info {
            tci_prev_tv: &raw const UTC,
            tci_prev_tz: &raw const ZONE,
            tci_cur_tv: if tv.is_null() { &raw const UTC } else { tv },
            tci_cur_tz: if tz.is_null() { &raw const ZONE } else { tz },
            tci_newly_synced: !os_time_is_set(),
        };
        if !tv.is_null() {
            let now = os_time_get();
            UPTIME = after_delta(UPTIME.tv_sec, UPTIME.tv_usec, now.wrapping_sub(BASE_TICK));
            copy(tv, &raw mut UTC, 1);
            BASE_TICK = now;
        }
        if !tz.is_null() {
            copy(tz, &raw mut ZONE, 1);
        }
        c::os_arch_restore_sr(sr);
        let mut listener = FIRST;
        while !listener.is_null() {
            let func = (*listener).tcl_fn.expect("null time change callback");
            func(&raw const info, (*listener).tcl_arg);
            // The callback may have changed the next entry. Its own node
            // must remain valid through this read, as in STAILQ_FOREACH.
            listener = (*listener).tcl_next.stqe_next;
        }
    }
    0
}
unsafe fn write_timeval(tv: *mut os_timeval, value: os_timeval) {
    // SAFETY: Caller supplies aligned writable storage. os_timeradd assigns
    // the two public fields individually, preserving any trailing ABI padding.
    unsafe {
        (*tv).tv_sec = value.tv_sec;
        (*tv).tv_usec = value.tv_usec;
    }
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_gettimeofday(tv: *mut os_timeval, tz: *mut os_timezone) -> c_int {
    // SAFETY: Caller supplies optional writable destinations. Snapshot or
    // copy under the previous mask, including when called inside a callback.
    unsafe {
        let sr = c::os_arch_save_sr();
        if !tv.is_null() {
            write_timeval(
                tv,
                after_delta(
                    UTC.tv_sec,
                    UTC.tv_usec,
                    os_time_get().wrapping_sub(BASE_TICK),
                ),
            );
        }
        if !tz.is_null() {
            copy(&raw const ZONE, tz, 1);
        }
        c::os_arch_restore_sr(sr);
    }
    0
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_get_uptime(tv: *mut os_timeval) {
    // SAFETY: Caller supplies writable output. Capture the base in the
    // critical section and perform the conversion after restoring the mask.
    unsafe {
        let sr = c::os_arch_save_sr();
        let sec = UPTIME.tv_sec;
        let usec = UPTIME.tv_usec;
        let delta = os_time_get().wrapping_sub(BASE_TICK);
        c::os_arch_restore_sr(sr);
        write_timeval(tv, after_delta(sec, usec, delta));
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_get_uptime_usec() -> i64 {
    let mut tv = ZERO;
    // SAFETY: Valid local output only; no pointer escapes the time snapshot.
    unsafe {
        os_get_uptime(&raw mut tv);
    }
    tv.tv_sec
        .wrapping_mul(1_000_000)
        .wrapping_add(i64::from(tv.tv_usec))
}

unsafe fn store_converted(value: u64, out: *mut u32) -> c_int {
    if value > u64::from(u32::MAX) {
        return c::os_error_OS_EINVAL as c_int;
    }
    // SAFETY: Successful conversions require writable output. On overflow
    // leave the caller's value untouched.
    unsafe {
        out.write(value as u32);
    }
    0
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_time_ms_to_ticks(ms: u32, out: *mut os_time_t) -> c_int {
    // SAFETY: Forward the caller's output contract only after computing in u64.
    unsafe { store_converted(u64::from(ms) * u64::from(HZ) / 1000, out) }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_time_ticks_to_ms(ticks: os_time_t, out: *mut u32) -> c_int {
    // SAFETY: Forward the caller's output contract; syscfg requires nonzero HZ.
    unsafe { store_converted(u64::from(ticks) * 1000 / u64::from(HZ), out) }
}
