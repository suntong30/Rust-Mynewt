// SPDX-License-Identifier: Apache-2.0
//! Fixed-size blocks in caller-owned backing arrays. The free link overlays the
//! first bytes of a free block; on native, a C block can be only four-byte aligned.
use crate::ffi as c;
use c::{os_error_t, os_memblock, os_mempool, os_mempool_ext, os_mempool_info, os_mempool_list};
use core::ffi::{c_char, c_int, c_void};
use core::mem::size_of;
use core::ptr::null_mut;

signature!(os_mempool_init, (*mut os_mempool, u16, u32, *mut c_void, *mut c_char) -> os_error_t);
signature!(os_mempool_ext_init, (*mut os_mempool_ext, u16, u32, *mut c_void, *mut c_char) -> os_error_t);
signature!(os_mempool_module_init, () -> ());
signature!(os_mempool_unregister, (*mut os_mempool) -> os_error_t);
signature!(os_mempool_clear, (*mut os_mempool) -> os_error_t);
signature!(os_mempool_is_sane, (*const os_mempool) -> bool);
signature!(os_memblock_from, (*const os_mempool, *const c_void) -> c_int);
signature!(os_memblock_get, (*mut os_mempool) -> *mut c_void);
signature!(os_memblock_put, (*mut os_mempool, *mut c_void) -> os_error_t);
signature!(os_memblock_put_from_cb, (*mut os_mempool, *mut c_void) -> os_error_t);
signature!(os_mempool_info_get_next, (*mut os_mempool, *mut os_mempool_info) -> *mut os_mempool);
signature!(os_mempool_get, (*const c_char, *mut os_mempool_info) -> *mut os_mempool);

#[unsafe(no_mangle)]
pub static mut g_os_mempool_list: os_mempool_list = os_mempool_list {
    stqh_first: null_mut(),
    stqh_last: null_mut(),
};

const EXT: u8 = c::RUST_MYNEWT_POOL_EXT as u8;
const ALIGN: u32 = c::RUST_MYNEWT_ALIGNMENT as u32;
const OK: os_error_t = c::os_error_OS_OK;
const INVALID: os_error_t = c::os_error_OS_INVALID_PARM;
const POISON: u32 = 0xde7ec7ed;
const GUARD: u32 = 0xbaff1ed1;

fn aligned(size: u32) -> u32 {
    size.wrapping_add(ALIGN - 1) & !(ALIGN - 1)
}

unsafe fn stride(mp: *const os_mempool) -> u32 {
    // SAFETY: mp is a live descriptor. Extended pools omit the guard word.
    unsafe {
        let bytes = aligned((*mp).mp_block_size);
        if c::RUST_MYNEWT_POOL_GUARD != 0 && (*mp).mp_flags & EXT == 0 {
            bytes.wrapping_add(size_of::<c::os_membuf_t>() as u32)
        } else {
            bytes
        }
    }
}

unsafe fn poison(mp: *const os_mempool, block: *mut u8, check: bool) {
    // SAFETY: Caller holds the block or serializes inspection of the free list.
    // The link itself is excluded from the poison region.
    unsafe {
        if c::RUST_MYNEWT_POOL_POISON == 0 || (check && c::RUST_MYNEWT_ASSERTIONS == 0) {
            return;
        }
        for i in size_of::<os_memblock>() / 4..aligned((*mp).mp_block_size) as usize / 4 {
            let word = block.cast::<u32>().add(i);
            if !check {
                word.write(POISON);
            } else if word.read() != POISON {
                c::rust_mynewt_kernel_assert_failed();
            }
        }
    }
}
unsafe fn guard(mp: *const os_mempool, block: *mut u8, check: bool) {
    // SAFETY: OS_MEMPOOL_SIZE reserves an aligned guard after every ordinary block.
    unsafe {
        if c::RUST_MYNEWT_POOL_GUARD == 0 || (*mp).mp_flags & EXT != 0 {
            return;
        }
        let word = block
            .add(aligned((*mp).mp_block_size) as usize)
            .cast::<u32>();
        if !check {
            word.write(GUARD);
        } else if c::RUST_MYNEWT_ASSERTIONS != 0 && word.read() != GUARD {
            c::rust_mynewt_kernel_assert_failed();
        }
    }
}

unsafe fn rebuild(mp: *mut os_mempool, first: *mut u8, blocks: u16) {
    // SAFETY: Caller has exclusive use of the pool during init/clear. Each stride
    // remains inside its C array. Block links can have weaker alignment than a pointer.
    unsafe {
        let step = stride(mp) as usize;
        let mut block = first;
        for i in 0..blocks {
            poison(mp, block, false);
            guard(mp, block, false);
            let next = if i + 1 < blocks {
                block.add(step)
            } else {
                null_mut()
            };
            block.cast::<*mut u8>().write_unaligned(next);
            block = next;
        }
    }
}

unsafe fn init(
    mp: *mut os_mempool,
    blocks: u16,
    size: u32,
    buf: *mut c_void,
    name: *mut c_char,
    flags: u8,
) -> os_error_t {
    if mp.is_null() || size == 0 || (blocks != 0 && buf.is_null()) {
        return INVALID;
    }
    if buf.addr() & (ALIGN as usize - 1) != 0 {
        return c::os_error_OS_MEM_NOT_ALIGNED;
    }
    // SAFETY: Both C descriptors and backing array remain live while registered.
    // Registration/unregistration and traversal are serialized by the application.
    unsafe {
        (*mp).mp_block_size = size;
        (*mp).mp_num_blocks = blocks;
        (*mp).mp_num_free = blocks;
        (*mp).mp_min_free = blocks;
        (*mp).mp_flags = flags;
        (*mp).mp_membuf_addr = buf as usize;
        (*mp).name = name;
        (*mp).__bindgen_anon_1.slh_first = buf.cast();
        rebuild(mp, buf.cast(), blocks);
        (*mp).mp_list.stqe_next = null_mut();
        *g_os_mempool_list.stqh_last = mp;
        g_os_mempool_list.stqh_last = &raw mut (*mp).mp_list.stqe_next;
    }
    OK
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_mempool_init(
    mp: *mut os_mempool,
    blocks: u16,
    size: u32,
    buf: *mut c_void,
    name: *mut c_char,
) -> os_error_t {
    // SAFETY: Forward the ordinary C pool and caller-owned buffer.
    unsafe { init(mp, blocks, size, buf, name, 0) }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_mempool_ext_init(
    ext: *mut os_mempool_ext,
    blocks: u16,
    size: u32,
    buf: *mut c_void,
    name: *mut c_char,
) -> os_error_t {
    // SAFETY: mpe_mp is the offset-zero prefix; only touch extensions after successful init.
    unsafe {
        let rc = init(ext.cast(), blocks, size, buf, name, EXT);
        if rc == OK {
            (*ext).mpe_put_cb = None;
            (*ext).mpe_put_arg = null_mut();
        }
        rc
    }
}
#[cfg_attr(feature = "core", inline(never))]
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_mempool_module_init() {
    // SAFETY: Performed by serialized system initialization; establish the self pointer in place.
    unsafe {
        g_os_mempool_list.stqh_first = null_mut();
        g_os_mempool_list.stqh_last = &raw mut g_os_mempool_list.stqh_first;
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_mempool_unregister(mp: *mut os_mempool) -> os_error_t {
    // SAFETY: A slot is either the head or a link in a still-registered descriptor.
    unsafe {
        let mut slot = &raw mut g_os_mempool_list.stqh_first;
        while !(*slot).is_null() {
            let cur = *slot;
            if cur == mp {
                *slot = (*cur).mp_list.stqe_next;
                if (*slot).is_null() {
                    g_os_mempool_list.stqh_last = slot;
                }
                return OK;
            }
            slot = &raw mut (*cur).mp_list.stqe_next;
        }
        INVALID
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_mempool_clear(mp: *mut os_mempool) -> os_error_t {
    if mp.is_null() {
        return INVALID;
    }
    // SAFETY: Reset requires all clients to relinquish their blocks. Upstream even
    // initializes the first slot of a zero-count pool when storage was supplied.
    unsafe {
        let first = (*mp).mp_membuf_addr as *mut u8;
        let count = (*mp).mp_num_blocks;
        (*mp).mp_num_free = count;
        (*mp).mp_min_free = count;
        (*mp).__bindgen_anon_1.slh_first = first.cast();
        // C clear writes a final free link even when count is zero. A pool
        // initialized with (0, NULL) has no such slot. Fault explicitly before
        // forming a null destination for that undefined C operation.
        assert!(!first.is_null(), "clear requires a writable first block");
        rebuild(mp, first, count.max(1));
        OK
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_memblock_from(mp: *const os_mempool, block: *const c_void) -> c_int {
    // SAFETY: Only the descriptor is read. The candidate address is never dereferenced.
    unsafe {
        let step = stride(mp);
        let start = (*mp).mp_membuf_addr;
        let addr = block.addr();
        let end = start.wrapping_add(step.wrapping_mul((*mp).mp_num_blocks.into()) as usize);
        (addr >= start && addr < end && (addr - start) % step as usize == 0).into()
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_mempool_is_sane(mp: *const os_mempool) -> bool {
    // SAFETY: Caller serializes pool inspection. Check membership before following each link.
    unsafe {
        let mut p = (*mp).__bindgen_anon_1.slh_first;
        while !p.is_null() {
            if os_memblock_from(mp, p.cast()) == 0 {
                return false;
            }
            poison(mp, p.cast(), true);
            guard(mp, p.cast(), true);
            p = p.cast::<*mut os_memblock>().read_unaligned();
        }
        true
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_memblock_get(mp: *mut os_mempool) -> *mut c_void {
    // SAFETY: Remove the block and update the counts under the saved IRQ mask.
    // After removal the returned storage belongs to the caller.
    unsafe {
        #[cfg(mynewt_mempool_trace)]
        c::SEGGER_SYSVIEW_RecordU32(c::RUST_MYNEWT_TRACE_BLOCK_GET as _, mp as u32);
        let mut p = null_mut::<os_memblock>();
        if !mp.is_null() {
            let sr = c::os_arch_save_sr();
            if (*mp).mp_num_free != 0 {
                p = (*mp).__bindgen_anon_1.slh_first;
                (*mp).__bindgen_anon_1.slh_first = p.cast::<*mut os_memblock>().read_unaligned();
                (*mp).mp_num_free -= 1;
                (*mp).mp_min_free = (*mp).mp_min_free.min((*mp).mp_num_free);
            }
            c::os_arch_restore_sr(sr);
            if !p.is_null() {
                poison(mp, p.cast(), true);
                guard(mp, p.cast(), true);
            }
        }
        #[cfg(mynewt_mempool_trace)]
        c::SEGGER_SYSVIEW_RecordEndCallU32(c::RUST_MYNEWT_TRACE_BLOCK_GET as _, p as u32);
        p.cast()
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_memblock_put_from_cb(
    mp: *mut os_mempool,
    block: *mut c_void,
) -> os_error_t {
    // SAFETY: The caller still owns this block. Validate before linking it;
    // once published under the IRQ mask no caller accesses its old contents.
    unsafe {
        #[cfg(mynewt_mempool_trace)]
        c::SEGGER_SYSVIEW_RecordU32x2(c::RUST_MYNEWT_TRACE_BLOCK_CB as _, mp as u32, block as u32);
        guard(mp, block.cast(), true);
        poison(mp, block.cast(), false);
        let sr = c::os_arch_save_sr();
        block
            .cast::<*mut os_memblock>()
            .write_unaligned((*mp).__bindgen_anon_1.slh_first);
        (*mp).__bindgen_anon_1.slh_first = block.cast();
        (*mp).mp_num_free = (*mp).mp_num_free.wrapping_add(1);
        c::os_arch_restore_sr(sr);
        #[cfg(mynewt_mempool_trace)]
        c::SEGGER_SYSVIEW_RecordEndCallU32(c::RUST_MYNEWT_TRACE_BLOCK_CB as _, OK as u32);
        OK
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_memblock_put(mp: *mut os_mempool, block: *mut c_void) -> os_error_t {
    // SAFETY: A valid block is returned once, to its original pool. The extension
    // owns the decision to release or retain it. No borrow/mask spans the callback.
    unsafe {
        #[cfg(mynewt_mempool_trace)]
        c::SEGGER_SYSVIEW_RecordU32x2(c::RUST_MYNEWT_TRACE_BLOCK_PUT as _, mp as u32, block as u32);
        let rc = if mp.is_null() || block.is_null() {
            INVALID
        } else {
            if c::RUST_MYNEWT_POOL_CHECK != 0 {
                if c::RUST_MYNEWT_ASSERTIONS != 0 && os_memblock_from(mp, block) == 0 {
                    c::rust_mynewt_kernel_assert_failed();
                }
                let sr = c::os_arch_save_sr();
                if c::RUST_MYNEWT_ASSERTIONS != 0 {
                    let mut p = (*mp).__bindgen_anon_1.slh_first;
                    while !p.is_null() {
                        if p.cast() == block {
                            c::rust_mynewt_kernel_assert_failed();
                        }
                        p = p.cast::<*mut os_memblock>().read_unaligned();
                    }
                }
                c::os_arch_restore_sr(sr);
            }
            let ext = mp.cast::<os_mempool_ext>();
            let cb = if (*mp).mp_flags & EXT != 0 {
                (*ext).mpe_put_cb
            } else {
                None
            };
            if let Some(f) = cb {
                f(ext, block, (*ext).mpe_put_arg)
            } else {
                os_memblock_put_from_cb(mp, block)
            }
        };
        #[cfg(mynewt_mempool_trace)]
        c::SEGGER_SYSVIEW_RecordEndCallU32(c::RUST_MYNEWT_TRACE_BLOCK_PUT as _, rc as u32);
        rc
    }
}
unsafe fn info(mp: *mut os_mempool, out: *mut os_mempool_info) {
    // SAFETY: out is caller-writable and the registered C name is NUL terminated.
    // Match strncat on an empty destination, leaving bytes past the terminator intact.
    unsafe {
        (*out).omi_block_size = (*mp).mp_block_size as i32;
        (*out).omi_num_blocks = (*mp).mp_num_blocks.into();
        (*out).omi_num_free = (*mp).mp_num_free.into();
        (*out).omi_min_free = (*mp).mp_min_free.into();
        let dst = (&raw mut (*out).omi_name).cast::<c_char>();
        let mut i = 0;
        while i + 1 < c::RUST_MYNEWT_POOL_NAME as usize {
            let ch = *(*mp).name.add(i);
            if ch == 0 {
                break;
            }
            *dst.add(i) = ch;
            i += 1;
        }
        *dst.add(i) = 0;
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_mempool_info_get_next(
    mp: *mut os_mempool,
    out: *mut os_mempool_info,
) -> *mut os_mempool {
    // SAFETY: Registry enumeration is serialized; the destination is required only for a found entry.
    unsafe {
        let next = if mp.is_null() {
            g_os_mempool_list.stqh_first
        } else {
            (*mp).mp_list.stqe_next
        };
        if !next.is_null() {
            info(next, out);
        }
        next
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_mempool_get(
    name: *const c_char,
    out: *mut os_mempool_info,
) -> *mut os_mempool {
    // SAFETY: Both keys are C strings while registered. The info destination is optional.
    unsafe {
        let mut mp = g_os_mempool_list.stqh_first;
        while !mp.is_null() {
            if c::strcmp(name, (*mp).name) == 0 {
                if !out.is_null() {
                    info(mp, out);
                }
                break;
            }
            mp = (*mp).mp_list.stqe_next;
        }
        mp
    }
}
