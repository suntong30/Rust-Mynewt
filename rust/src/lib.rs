// SPDX-License-Identifier: Apache-2.0
#![no_std]
#![deny(unsafe_op_in_unsafe_fn, static_mut_refs)]

#[cfg(not(test))]
// Pin both sides of every exported function to the types from the target headers.
macro_rules! signature {
    ($name:ident, ($($arg:ty),*) -> $ret:ty) => {
        const _: unsafe extern "C" fn($($arg),*) -> $ret = c::$name;
        const _: unsafe extern "C" fn($($arg),*) -> $ret = $name;
    };
}
#[cfg(not(test))]
mod sched;
#[cfg(not(test))]
mod tailq;
#[cfg(not(test))]
// C's OS_TIME_TICK_* compares the signed, wrapping difference.
pub(crate) fn tick_delta(a: ffi::os_time_t, b: ffi::os_time_t) -> ffi::os_stime_t {
    a.wrapping_sub(b) as ffi::os_stime_t
}

#[cfg(all(not(test), feature = "mbuf"))]
mod mbuf;
#[cfg(all(not(test), feature = "mempool"))]
mod mempool;
#[cfg(all(not(test), feature = "msys"))]
mod msys;

#[cfg(all(not(test), feature = "eventq"))]
mod eventq;
#[cfg(all(not(test), feature = "mutex"))]
mod mutex;
#[cfg(all(not(test), feature = "sem"))]
mod sem;
#[cfg(all(not(test), feature = "sem"))]
mod wait;

#[cfg(all(not(test), feature = "callout"))]
mod callout;
#[cfg(all(not(test), feature = "task"))]
mod task;
#[cfg(all(not(test), feature = "time"))]
mod time;

#[cfg(not(test))]
#[allow(
    non_camel_case_types,
    non_snake_case,
    non_upper_case_globals,
    dead_code
)]
mod ffi {
    include!(env!("MYNEWT_RUST_BINDINGS"));
    include!(env!("MYNEWT_RUST_LAYOUT"));
    // The header declaration and the implementation must both match this ABI.
    const _: unsafe extern "C" fn(u32) -> u32 = rust_mynewt_marker;
    const _: extern "C" fn(u32) -> u32 = super::rust_mynewt_marker;
}

fn marker(seed: u32, ticks_per_second: u32) -> u32 {
    seed.rotate_left(7) ^ ticks_per_second
}

#[cfg(not(test))]
// SAFETY: The unique unmangled name has a uint32_t(uint32_t) C declaration.
// Both the input and return value travel by value. No storage is shared.
#[unsafe(no_mangle)]
pub extern "C" fn rust_mynewt_marker(seed: u32) -> u32 {
    marker(seed, u32::from(ffi::RUST_MYNEWT_TICKS))
}

#[cfg(not(test))]
#[panic_handler]
fn panic(_: &core::panic::PanicInfo<'_>) -> ! {
    // SAFETY: These instructions intentionally fault in the two supported
    // environments. They access no memory and cannot return or unwind.
    #[cfg(target_arch = "arm")]
    unsafe {
        core::arch::asm!("udf #0", options(noreturn, nomem, nostack))
    }
    #[cfg(any(target_arch = "x86_64", target_arch = "x86"))]
    unsafe {
        core::arch::asm!("ud2", options(noreturn, nomem, nostack))
    }
}

#[cfg(test)]
mod tests {
    use super::marker;

    #[test]
    fn marker_preserves_bits_across_rotation() {
        assert_eq!(marker(0x0102_0304, 0), 0x8101_8200);
        assert_eq!(marker(0x8000_0001, 0), 0xc0);
    }

    #[test]
    fn marker_uses_the_configured_tick_rate() {
        assert_eq!(marker(0, 128), 128);
        assert_eq!(marker(u32::MAX, 1000), !1000u32);
    }
}

#[cfg(all(not(test), feature = "core"))]
mod init;
#[cfg(all(not(test), feature = "core"))]
mod sanity;
#[cfg(all(not(test), feature = "core"))]
mod device;
#[cfg(all(not(test), feature = "core"))]
mod cputime;
#[cfg(all(not(test), feature = "core"))]
mod endian;
#[cfg(all(not(test), feature = "core"))]
mod heap;
#[cfg(all(not(test), feature = "core", target_arch = "arm"))]
mod cortex_m4;
#[cfg(all(not(test), feature = "core", mynewt_stacktrace))]
mod stacktrace;
