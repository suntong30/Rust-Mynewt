// SPDX-License-Identifier: Apache-2.0
//! Registered mbuf pools, ordered by payload capacity. Pool registration and
//! reset are serialized by the application, as on the original single-core port.
use crate::ffi as c;
use c::{os_mbuf, os_mbuf_list, os_mbuf_pkthdr, os_mbuf_pool};
use core::ffi::c_int;
use core::ptr::null_mut;

signature!(os_msys_register, (*mut os_mbuf_pool)->c_int);
signature!(os_msys_reset, ()->());
signature!(os_msys_get, (u16,u16)->*mut os_mbuf);
signature!(os_msys_get_pkthdr, (u16,u16)->*mut os_mbuf);
signature!(os_msys_num_free, ()->c_int);
signature!(os_msys_count, ()->c_int);
signature!(os_msys_init, ()->());
#[cfg(mynewt_test_pool_list)]
signature!(get_msys_pool_list, ()->*mut os_mbuf_list);

static mut POOLS: os_mbuf_list = os_mbuf_list {
    stqh_first: null_mut(),
    // SAFETY: The registry never moves. The empty tail points at its own first slot before sysinit.
    stqh_last: unsafe { &raw mut POOLS.stqh_first },
};
#[cfg(mynewt_test_pool_list)]
#[unsafe(no_mangle)]
pub unsafe extern "C" fn get_msys_pool_list() -> *mut os_mbuf_list {
    &raw mut POOLS
}

#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_msys_reset() {
    // SAFETY: Reset forgets registrations without freeing caller-owned pools or bytes.
    unsafe {
        POOLS.stqh_first = null_mut();
        POOLS.stqh_last = &raw mut POOLS.stqh_first;
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_msys_register(pool: *mut os_mbuf_pool) -> c_int {
    // SAFETY: Caller supplies a stable, currently unlinked descriptor and serializes registry changes.
    unsafe {
        let mut slot = &raw mut POOLS.stqh_first;
        while !(*slot).is_null() && (**slot).omp_databuf_len <= (*pool).omp_databuf_len {
            slot = &raw mut (**slot).omp_next.stqe_next;
        }
        (*pool).omp_next.stqe_next = *slot;
        *slot = pool;
        if (*pool).omp_next.stqe_next.is_null() {
            POOLS.stqh_last = &raw mut (*pool).omp_next.stqe_next;
        }
        0
    }
}

unsafe fn find(size: u16) -> *mut os_mbuf_pool {
    // SAFETY: Read live registered descriptors. Free counts are advisory snapshots;
    // actual allocation is protected by os_memblock_get, without a second selection.
    unsafe {
        let mut candidate = null_mut();
        let mut p = POOLS.stqh_first;
        while !p.is_null() {
            if (*(*p).omp_pool).mp_num_free != 0 {
                candidate = p;
                if size <= (*p).omp_databuf_len {
                    break;
                }
            }
            p = (*p).omp_next.stqe_next;
        }
        candidate
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_msys_get(size: u16, leading: u16) -> *mut os_mbuf {
    // SAFETY: Registration keeps pool storage valid through the allocation.
    unsafe {
        let p = find(if size == 0 { u16::MAX } else { size });
        if p.is_null() {
            null_mut()
        } else {
            c::os_mbuf_get(p, leading)
        }
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_msys_get_pkthdr(size: u16, user: u16) -> *mut os_mbuf {
    // SAFETY: Selection uses the C uint16_t sum. The underlying get takes an
    // eight-bit user-header length, including for values narrowed by a C caller.
    unsafe {
        let n = size
            .wrapping_add(user)
            .wrapping_add(core::mem::size_of::<os_mbuf_pkthdr>() as u16);
        let p = find(if size == 0 { u16::MAX } else { n });
        if p.is_null() {
            null_mut()
        } else {
            c::os_mbuf_get_pkthdr(p, user as u8)
        }
    }
}
unsafe fn count(free: bool) -> c_int {
    // SAFETY: Each list member points to a live backing mempool.
    unsafe {
        let mut n = 0i32;
        let mut p = POOLS.stqh_first;
        while !p.is_null() {
            let mp = (*p).omp_pool;
            n = n.wrapping_add(i32::from(if free {
                (*mp).mp_num_free
            } else {
                (*mp).mp_num_blocks
            }));
            p = (*p).omp_next.stqe_next;
        }
        n
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_msys_count() -> c_int {
    // SAFETY: Read the externally serialized registry.
    unsafe { count(false) }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_msys_num_free() -> c_int {
    // SAFETY: The result is a snapshot; no allocation or callback occurs during enumeration.
    unsafe { count(true) }
}

#[cfg(any(mynewt_msys_1_enabled, mynewt_msys_2_enabled))]
struct SystemPool<const N: usize> {
    data: [c::os_membuf_t; N],
    mp: c::os_mempool,
    pool: os_mbuf_pool,
}
#[cfg(any(mynewt_msys_1_enabled, mynewt_msys_2_enabled))]
impl<const N: usize> SystemPool<N> {
    const fn new() -> Self {
        // SAFETY: Like the original C static objects all fields admit a zero representation.
        unsafe { core::mem::zeroed() }
    }
    unsafe fn init(this: *mut Self, n: i32, size: i32, name: *const core::ffi::c_char) {
        // SAFETY: Each field has its native C alignment. Both descriptors and all
        // C-sized words have static lifetime. The saved name points to immutable static bytes.
        unsafe {
            let pool = &raw mut (*this).pool;
            let rc = c::mem_init_mbuf_pool(
                (&raw mut (*this).data).cast(),
                &raw mut (*this).mp,
                pool,
                n,
                size,
                name.cast_mut(),
            );
            if rc != 0 {
                c::rust_mynewt_sysinit_check(rc);
            }
            let rc = os_msys_register(pool);
            if rc != 0 {
                c::rust_mynewt_sysinit_check(rc);
            }
        }
    }
}
#[cfg(mynewt_msys_1_enabled)]
static mut POOL1: SystemPool<{ c::RUST_MYNEWT_MSYS_1_WORDS as usize }> = SystemPool::new();
#[cfg(mynewt_msys_2_enabled)]
static mut POOL2: SystemPool<{ c::RUST_MYNEWT_MSYS_2_WORDS as usize }> = SystemPool::new();

#[cfg(mynewt_msys_sanity)]
// SAFETY: C registers this zero-initialized descriptor once during sysinit; it never moves.
static mut SANITY: c::os_sanity_check = unsafe { core::mem::zeroed() };
#[cfg(mynewt_msys_sanity)]
unsafe extern "C" fn sanity(_: *mut c::os_sanity_check, _: *mut core::ffi::c_void) -> c_int {
    // SAFETY: The sanity task examines the configured registry in size order.
    // Upstream uses the first and second entries for the respective threshold.
    unsafe {
        let mut idx = 0;
        let mut p = POOLS.stqh_first;
        while !p.is_null() {
            let minimum = match idx {
                0 => c::RUST_MYNEWT_MSYS_1_MIN as i32,
                1 => c::RUST_MYNEWT_MSYS_2_MIN as i32,
                _ => {
                    if c::RUST_MYNEWT_ASSERTIONS != 0 {
                        c::rust_mynewt_kernel_assert_failed();
                    }
                    0
                }
            };
            if i32::from((*(*p).omp_pool).mp_num_free) < minimum {
                return c::os_error_OS_ENOMEM as i32;
            }
            idx += 1;
            p = (*p).omp_next.stqe_next;
        }
        0
    }
}
#[cfg_attr(feature = "core", inline(never))]
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_msys_init() {
    // SAFETY: Original serialized sysinit order: reset, initialize/register the
    // enabled fixed pools, then register the persistent sanity callback.
    unsafe {
        os_msys_reset();
        #[cfg(mynewt_msys_1_enabled)]
        SystemPool::init(
            &raw mut POOL1,
            c::RUST_MYNEWT_MSYS_1_COUNT as i32,
            c::RUST_MYNEWT_MSYS_1_SIZE as i32,
            c"msys_1".as_ptr(),
        );
        #[cfg(mynewt_msys_2_enabled)]
        SystemPool::init(
            &raw mut POOL2,
            c::RUST_MYNEWT_MSYS_2_COUNT as i32,
            c::RUST_MYNEWT_MSYS_2_SIZE as i32,
            c"msys_2".as_ptr(),
        );
        #[cfg(mynewt_msys_sanity)]
        {
            SANITY.sc_func = Some(sanity);
            SANITY.sc_checkin_itvl = c::RUST_MYNEWT_MSYS_INTERVAL as _;
            let rc = c::os_sanity_check_register(&raw mut SANITY);
            if rc != 0 {
                c::rust_mynewt_sysinit_check(rc);
            }
        }
    }
}
