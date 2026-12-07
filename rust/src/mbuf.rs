/*
 * Software in this file is based heavily on code written in the FreeBSD source
 * code repostiory.  While the code is written from scratch, it contains
 * many of the ideas and logic flow in the original source, this is a
 * derivative work, and the following license applies as well:
 *
 * Copyright (c) 1982, 1986, 1988, 1991, 1993
 *  The Regents of the University of California.  All rights reserved.
 *
 * Redistribution and use in source and binary forms, with or without
 * modification, are permitted provided that the following conditions
 * are met:
 * 1. Redistributions of source code must retain the above copyright
 *    notice, this list of conditions and the following disclaimer.
 * 2. Redistributions in binary form must reproduce the above copyright
 *    notice, this list of conditions and the following disclaimer in the
 *    documentation and/or other materials provided with the distribution.
 * 4. Neither the name of the University nor the names of its contributors
 *    may be used to endorse or promote products derived from this software
 *    without specific prior written permission.
 *
 * THIS SOFTWARE IS PROVIDED BY THE REGENTS AND CONTRIBUTORS ``AS IS'' AND
 * ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
 * IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE
 * ARE DISCLAIMED.  IN NO EVENT SHALL THE REGENTS OR CONTRIBUTORS BE LIABLE
 * FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
 * DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS
 * OR SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION)
 * HOWEVER CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT
 * LIABILITY, OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY
 * OUT OF THE USE OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF
 * SUCH DAMAGE.
 *
 */
// SPDX-License-Identifier: BSD-3-Clause
//! Mynewt packet buffers, including the in-block header, chained data and mqueue.
use crate::ffi as c;
use c::{os_event_fn, os_eventq, os_mbuf, os_mbuf_pkthdr, os_mbuf_pool, os_mempool, os_mqueue};
use core::ffi::{c_int, c_void};
use core::mem::size_of;
use core::ptr::{copy, copy_nonoverlapping, null_mut, write_bytes};

signature!(os_mbuf_pool_init, (*mut os_mbuf_pool,*mut os_mempool,u16,u16)->c_int);
signature!(os_mbuf_get, (*mut os_mbuf_pool,u16)->*mut os_mbuf);
signature!(os_mbuf_get_pkthdr, (*mut os_mbuf_pool,u8)->*mut os_mbuf);
signature!(os_mbuf_free, (*mut os_mbuf)->c_int);
signature!(os_mbuf_free_chain, (*mut os_mbuf)->c_int);
signature!(os_mbuf_len, (*const os_mbuf)->u16);
signature!(os_mbuf_off, (*const os_mbuf,c_int,*mut u16)->*mut os_mbuf);
signature!(os_mbuf_append, (*mut os_mbuf,*const c_void,u16)->c_int);
signature!(os_mbuf_appendfrom, (*mut os_mbuf,*const os_mbuf,u16,u16)->c_int);
signature!(os_mbuf_dup, (*mut os_mbuf)->*mut os_mbuf);
signature!(os_mbuf_copydata, (*const os_mbuf,c_int,c_int,*mut c_void)->c_int);
signature!(os_mbuf_copyinto, (*mut os_mbuf,c_int,*const c_void,c_int)->c_int);
signature!(os_mbuf_adj, (*mut os_mbuf,c_int)->());
signature!(os_mbuf_cmpf, (*const os_mbuf,c_int,*const c_void,c_int)->c_int);
signature!(os_mbuf_cmpm, (*const os_mbuf,u16,*const os_mbuf,u16,u16)->c_int);
signature!(os_mbuf_prepend, (*mut os_mbuf,c_int)->*mut os_mbuf);
signature!(os_mbuf_prepend_pullup, (*mut os_mbuf,u16)->*mut os_mbuf);
signature!(os_mbuf_concat, (*mut os_mbuf,*mut os_mbuf)->());
signature!(os_mbuf_extend, (*mut os_mbuf,u16)->*mut c_void);
signature!(os_mbuf_pullup, (*mut os_mbuf,u16)->*mut os_mbuf);
signature!(os_mbuf_trim_front, (*mut os_mbuf)->*mut os_mbuf);
signature!(os_mbuf_widen, (*mut os_mbuf,u16,u16)->c_int);
signature!(os_mbuf_pack_chains, (*mut os_mbuf,*mut os_mbuf)->*mut os_mbuf);
signature!(os_mqueue_init, (*mut os_mqueue, os_event_fn,*mut c_void)->c_int);
signature!(os_mqueue_get, (*mut os_mqueue)->*mut os_mbuf);
signature!(os_mqueue_put, (*mut os_mqueue,*mut os_eventq,*mut os_mbuf)->c_int);

// C's OS_ALIGNMENT can be smaller than align_of::<os_mbuf>() on native.
// Project the raw field and load/store it without constructing an aligned reference.
// These macros require an unsafe context and initialized, live C storage.
macro_rules! load {
    ($p:expr, $($field:ident).+) => {
        (&raw const (*$p).$($field).+).read_unaligned()
    };
}
macro_rules! store {
    ($p:expr, $($field:ident).+, $value:expr) => {
        (&raw mut (*$p).$($field).+).write_unaligned($value)
    };
}

fn storage(m: *const os_mbuf) -> *mut u8 {
    m.cast_mut().cast::<u8>().wrapping_add(size_of::<os_mbuf>())
}
fn header(m: *const os_mbuf) -> *mut os_mbuf_pkthdr {
    storage(m).cast()
}
unsafe fn packet(m: *const os_mbuf) -> bool {
    // SAFETY: Read only the field marking the live buffer as a packet head.
    unsafe { load!(m, om_pkthdr_len) as usize >= size_of::<os_mbuf_pkthdr>() }
}
unsafe fn leading(m: *const os_mbuf) -> u16 {
    // SAFETY: Data and optional header refer to the same caller-owned block.
    unsafe {
        let start = storage(m).addr()
            + if packet(m) {
                load!(m, om_pkthdr_len) as usize
            } else {
                0
            };
        load!(m, om_data).addr().wrapping_sub(start) as u16
    }
}
unsafe fn trailing(m: *const os_mbuf) -> u16 {
    // SAFETY: The pool descriptor is naturally aligned and outlives all of its blocks.
    unsafe {
        let end = storage(m).addr() + (*load!(m, om_omp)).omp_databuf_len as usize;
        end.wrapping_sub(load!(m, om_data).addr() + load!(m, om_len) as usize) as u16
    }
}
unsafe fn last(mut m: *mut os_mbuf) -> *mut os_mbuf {
    // SAFETY: Nonempty acyclic chain; the caller owns its links.
    unsafe {
        while !load!(m, om_next.sle_next).is_null() {
            m = load!(m, om_next.sle_next);
        }
        m
    }
}
unsafe fn grow_packet(m: *mut os_mbuf, delta: u16) {
    // SAFETY: Only packet heads contain this adjacent u16 field.
    unsafe {
        if packet(m) {
            let h = header(m);
            store!(h, omp_len, load!(h, omp_len).wrapping_add(delta));
        }
    }
}
unsafe fn copy_header(dst: *mut os_mbuf, src: *mut os_mbuf) {
    // SAFETY: Fresh empty destination from the source pool, with capacity for
    // the complete C packet header including opaque user bytes and padding.
    unsafe {
        if c::RUST_MYNEWT_ASSERTIONS != 0 && load!(dst, om_len) != 0 {
            c::rust_mynewt_kernel_assert_failed();
        }
        let n = load!(src, om_pkthdr_len);
        copy_nonoverlapping(storage(src), storage(dst), n as usize);
        store!(dst, om_pkthdr_len, n);
        store!(dst, om_data, storage(dst).add(n as usize));
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_mqueue_init(
    q: *mut os_mqueue,
    cb: os_event_fn,
    arg: *mut c_void,
) -> c_int {
    // SAFETY: Caller owns the naturally aligned queue for the lifetime of its embedded event.
    unsafe {
        (*q).mq_head.stqh_first = null_mut();
        (*q).mq_head.stqh_last = &raw mut (*q).mq_head.stqh_first;
        write_bytes(&raw mut (*q).mq_ev, 0, 1);
        (*q).mq_ev.ev_cb = cb;
        (*q).mq_ev.ev_arg = arg;
    }
    0
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_mqueue_get(q: *mut os_mqueue) -> *mut os_mbuf {
    // SAFETY: The saved interrupt mask serializes the queue. Return the original
    // allocation base preceding the dequeued, possibly weakly aligned packet header.
    unsafe {
        let sr = c::os_arch_save_sr();
        let h = (*q).mq_head.stqh_first;
        if !h.is_null() {
            (*q).mq_head.stqh_first = load!(h, omp_next.stqe_next);
            if (*q).mq_head.stqh_first.is_null() {
                (*q).mq_head.stqh_last = &raw mut (*q).mq_head.stqh_first;
            }
        }
        c::os_arch_restore_sr(sr);
        if h.is_null() {
            null_mut()
        } else {
            h.cast::<u8>().sub(size_of::<os_mbuf>()).cast()
        }
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_mqueue_put(
    q: *mut os_mqueue,
    evq: *mut os_eventq,
    m: *mut os_mbuf,
) -> c_int {
    // SAFETY: Enqueue transfers the packet head to mq. Tail can point inside a
    // four-byte-aligned packet. Post the embedded event after restoring the mask.
    unsafe {
        if !packet(m) {
            return c::os_error_OS_EINVAL as i32;
        }
        let h = header(m);
        let sr = c::os_arch_save_sr();
        store!(h, omp_next.stqe_next, null_mut());
        (*q).mq_head.stqh_last.write_unaligned(h);
        (*q).mq_head.stqh_last = &raw mut (*h).omp_next.stqe_next;
        c::os_arch_restore_sr(sr);
        if !evq.is_null() {
            c::os_eventq_put(evq, &raw mut (*q).mq_ev);
        }
        0
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_mbuf_pool_init(
    pool: *mut os_mbuf_pool,
    mp: *mut os_mempool,
    buf_len: u16,
    _nbufs: u16,
) -> c_int {
    // SAFETY: The C pool descriptors outlive any issued buffers; registration supplies the link later.
    unsafe {
        (*pool).omp_databuf_len = buf_len.wrapping_sub(size_of::<os_mbuf>() as u16);
        (*pool).omp_pool = mp;
    }
    0
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_mbuf_get(pool: *mut os_mbuf_pool, headroom: u16) -> *mut os_mbuf {
    // SAFETY: A successful get transfers an entire fixed backing block to us.
    // Initialize only C-defined fields, leaving payload and padding untouched.
    unsafe {
        #[cfg(mynewt_mbuf_trace)]
        c::SEGGER_SYSVIEW_RecordU32x2(
            c::RUST_MYNEWT_TRACE_MBUF_GET as _,
            pool as u32,
            headroom.into(),
        );
        let m = if headroom > (*pool).omp_databuf_len {
            null_mut()
        } else {
            c::os_memblock_get((*pool).omp_pool).cast::<os_mbuf>()
        };
        if !m.is_null() {
            store!(m, om_next.sle_next, null_mut());
            store!(m, om_flags, 0);
            store!(m, om_pkthdr_len, 0);
            store!(m, om_len, 0);
            store!(m, om_data, storage(m).add(headroom as usize));
            store!(m, om_omp, pool);
        }
        #[cfg(mynewt_mbuf_trace)]
        c::SEGGER_SYSVIEW_RecordEndCallU32(c::RUST_MYNEWT_TRACE_MBUF_GET as _, m as u32);
        m
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_mbuf_get_pkthdr(pool: *mut os_mbuf_pool, user: u8) -> *mut os_mbuf {
    // SAFETY: Allocate only if both C's one-byte header length and the block can hold the header.
    unsafe {
        #[cfg(mynewt_mbuf_trace)]
        c::SEGGER_SYSVIEW_RecordU32x2(c::RUST_MYNEWT_TRACE_MBUF_PKT as _, pool as u32, user.into());
        let n = user as usize + size_of::<os_mbuf_pkthdr>();
        let m = if n > 255 || n > (*pool).omp_databuf_len as usize {
            null_mut()
        } else {
            os_mbuf_get(pool, 0)
        };
        if !m.is_null() {
            store!(m, om_pkthdr_len, n as u8);
            store!(m, om_data, storage(m).add(n));
            let h = header(m);
            store!(h, omp_len, 0);
            store!(h, omp_flags, 0);
            store!(h, omp_next.stqe_next, null_mut());
        }
        #[cfg(mynewt_mbuf_trace)]
        c::SEGGER_SYSVIEW_RecordEndCallU32(c::RUST_MYNEWT_TRACE_MBUF_PKT as _, m as u32);
        m
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_mbuf_free(m: *mut os_mbuf) -> c_int {
    // SAFETY: Caller transfers this block once. A null pool identifies external
    // storage. A failing extended put retains the block; no field is read after put.
    unsafe {
        #[cfg(mynewt_mbuf_trace)]
        c::SEGGER_SYSVIEW_RecordU32(c::RUST_MYNEWT_TRACE_MBUF_FREE as _, m as u32);
        let pool = load!(m, om_omp);
        let rc = if pool.is_null() {
            0
        } else {
            c::os_memblock_put((*pool).omp_pool, m.cast()) as i32
        };
        #[cfg(mynewt_mbuf_trace)]
        c::SEGGER_SYSVIEW_RecordEndCallU32(c::RUST_MYNEWT_TRACE_MBUF_FREE as _, rc as u32);
        rc
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_mbuf_free_chain(mut m: *mut os_mbuf) -> c_int {
    // SAFETY: The successor is captured while the node is still live. Stop immediately
    // on the first failed put; that node and the remaining suffix stay with their owner.
    unsafe {
        #[cfg(mynewt_mbuf_trace)]
        c::SEGGER_SYSVIEW_RecordU32(c::RUST_MYNEWT_TRACE_MBUF_CHAIN as _, m as u32);
        let mut rc = 0;
        while !m.is_null() {
            let next = load!(m, om_next.sle_next);
            rc = os_mbuf_free(m);
            if rc != 0 {
                break;
            }
            m = next;
        }
        #[cfg(mynewt_mbuf_trace)]
        c::SEGGER_SYSVIEW_RecordEndCallU32(c::RUST_MYNEWT_TRACE_MBUF_CHAIN as _, rc as u32);
        rc
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_mbuf_len(mut m: *const os_mbuf) -> u16 {
    // SAFETY: Caller owns/read-serializes the acyclic chain; the C result wraps at 16 bits.
    unsafe {
        let mut n = 0u16;
        while !m.is_null() {
            n = n.wrapping_add(load!(m, om_len));
            m = load!(m, om_next.sle_next);
        }
        n
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_mbuf_off(
    m: *const os_mbuf,
    mut off: c_int,
    out: *mut u16,
) -> *mut os_mbuf {
    // SAFETY: Read-only traversal. Write the offset only on success, including the one-past-last offset.
    unsafe {
        let mut cur = m.cast_mut();
        while off >= 0 && !cur.is_null() {
            let n = i32::from(load!(cur, om_len));
            let next = load!(cur, om_next.sle_next);
            if off < n || (off == n && next.is_null()) {
                *out = off as u16;
                return cur;
            }
            off -= n;
            cur = next;
        }
        null_mut()
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_mbuf_append(m: *mut os_mbuf, data: *const c_void, len: u16) -> c_int {
    if m.is_null() {
        return c::os_error_OS_EINVAL as i32;
    }
    // SAFETY: The caller owns a live, acyclic chain for the duration of append.
    let (pool, tail, room) = unsafe {
        let tail = last(m);
        (load!(m, om_omp), tail, trailing(tail))
    };
    let copied = crate::packet::append_chunks(
        tail,
        len,
        room,
        || {
            // SAFETY: Allocate from the head's original pool. Only read its
            // capacity on success. Fresh buffers have zero length.
            let new = unsafe { os_mbuf_get(pool, 0) };
            core::ptr::NonNull::new(new).map(|p| (p.as_ptr(), unsafe { (*pool).omp_databuf_len }))
        },
        |node, bytes| {
            let count = bytes.end - bytes.start;
            // SAFETY: The input is readable and disjoint for len bytes. The
            // safe planner bounds both the range and the node's available space.
            unsafe {
                let used = load!(node, om_len);
                copy_nonoverlapping(
                    data.cast::<u8>().add(usize::from(bytes.start)),
                    load!(node, om_data).add(usize::from(used)),
                    usize::from(count),
                );
                store!(node, om_len, used.wrapping_add(count));
            }
        },
        |previous, new| {
            // SAFETY: new is initialized, owned and unlinked until this store.
            unsafe { store!(previous, om_next.sle_next, new) };
        },
    );
    // SAFETY: Only the successfully appended prefix contributes to the head.
    unsafe {
        grow_packet(m, copied);
    }
    if copied == len {
        0
    } else {
        c::os_error_OS_ENOMEM as i32
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_mbuf_appendfrom(
    dst: *mut os_mbuf,
    src: *const os_mbuf,
    offset: u16,
    mut len: u16,
) -> c_int {
    // SAFETY: Source chunks remain valid while appending to the destination chain.
    unsafe {
        let mut off = 0;
        let mut cur = os_mbuf_off(src, offset.into(), &raw mut off);
        while len > 0 {
            if cur.is_null() {
                return c::os_error_OS_EINVAL as i32;
            }
            let n = len.min(load!(cur, om_len) - off);
            let rc = os_mbuf_append(dst, load!(cur, om_data).add(off as usize).cast(), n);
            if rc != 0 {
                return rc;
            }
            len -= n;
            cur = load!(cur, om_next.sle_next);
            off = 0;
        }
        0
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_mbuf_dup(mut m: *mut os_mbuf) -> *mut os_mbuf {
    // SAFETY: Create independent blocks from each source node's own pool; release
    // only the newly allocated prefix if a later allocation fails.
    unsafe {
        let mut head = null_mut::<os_mbuf>();
        let mut prev = null_mut::<os_mbuf>();
        while !m.is_null() {
            let fresh = os_mbuf_get(load!(m, om_omp), leading(m));
            if !prev.is_null() {
                store!(prev, om_next.sle_next, fresh);
            }
            if fresh.is_null() {
                if !head.is_null() {
                    os_mbuf_free_chain(head);
                }
                return null_mut();
            }
            if head.is_null() {
                head = fresh;
                if packet(m) {
                    copy_header(fresh, m);
                }
            }
            store!(fresh, om_flags, load!(m, om_flags));
            let n = load!(m, om_len);
            store!(fresh, om_len, n);
            copy_nonoverlapping(load!(m, om_data), load!(fresh, om_data), n as usize);
            prev = fresh;
            m = load!(m, om_next.sle_next);
        }
        head
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_mbuf_copydata(
    mut m: *const os_mbuf,
    mut off: c_int,
    mut len: c_int,
    dst: *mut c_void,
) -> c_int {
    // SAFETY: The destination holds len writable bytes and does not overlap copied data.
    // A short chain leaves already copied bytes in the destination.
    unsafe {
        if off < 0 || len < 0 {
            return -1;
        }
        if len == 0 {
            return 0;
        }
        let mut out = dst.cast::<u8>();
        while off > 0 {
            if m.is_null() {
                return -1;
            }
            let n = i32::from(load!(m, om_len));
            if off < n {
                break;
            }
            off -= n;
            m = load!(m, om_next.sle_next);
        }
        while len > 0 && !m.is_null() {
            let n = (i32::from(load!(m, om_len)) - off).min(len);
            if n > 0 {
                copy_nonoverlapping(load!(m, om_data).add(off as usize), out, n as usize);
                out = out.add(n as usize);
            }
            len -= n;
            off = 0;
            m = load!(m, om_next.sle_next);
        }
        if len == 0 { 0 } else { -1 }
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_mbuf_adj(head: *mut os_mbuf, req: c_int) {
    // SAFETY: The caller owns the chain. Positive adjustment keeps empty headers
    // linked; a multi-buffer tail trim frees exactly the suffix past the trim point.
    unsafe {
        if head.is_null() {
            return;
        }
        let mut m = head;
        if req >= 0 {
            let mut rem = req;
            while !m.is_null() && rem > 0 {
                let n = i32::from(load!(m, om_len));
                if n <= rem {
                    rem -= n;
                    store!(m, om_len, 0);
                    m = load!(m, om_next.sle_next);
                } else {
                    store!(m, om_len, (n - rem) as u16);
                    store!(m, om_data, load!(m, om_data).add(rem as usize));
                    rem = 0;
                }
            }
            grow_packet(head, ((req - rem) as u16).wrapping_neg());
            return;
        }
        let trim = req.unsigned_abs();
        let mut total = 0u32;
        loop {
            total = total.wrapping_add(load!(m, om_len).into());
            let next = load!(m, om_next.sle_next);
            if next.is_null() {
                break;
            }
            m = next;
        }
        if u32::from(load!(m, om_len)) >= trim {
            store!(m, om_len, load!(m, om_len) - trim as u16);
            grow_packet(head, (trim as u16).wrapping_neg());
            return;
        }
        let mut keep = total.saturating_sub(trim);
        if packet(head) {
            store!(header(head), omp_len, keep as u16);
        }
        m = head;
        while !m.is_null() {
            let n = u32::from(load!(m, om_len));
            if n >= keep {
                store!(m, om_len, keep as u16);
                let next = load!(m, om_next.sle_next);
                if !next.is_null() {
                    os_mbuf_free_chain(next);
                    store!(m, om_next.sle_next, null_mut());
                }
                break;
            }
            keep -= n;
            m = load!(m, om_next.sle_next);
        }
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_mbuf_cmpf(
    m: *const os_mbuf,
    off: c_int,
    data: *const c_void,
    len: c_int,
) -> c_int {
    // SAFETY: Compare initialized payload only, using the target C memcmp return value.
    unsafe {
        if len <= 0 {
            return 0;
        }
        let mut pos = 0u16;
        let mut sub = 0;
        let mut cur = os_mbuf_off(m, off, &raw mut sub);
        while !cur.is_null() {
            let n = i32::from(load!(cur, om_len) - sub).min(len - i32::from(pos)) as u16;
            if n != 0 {
                let rc = c::memcmp(
                    load!(cur, om_data).add(sub as usize).cast(),
                    data.cast::<u8>().add(pos as usize).cast(),
                    n as _,
                );
                if rc != 0 {
                    return rc;
                }
            }
            pos = pos.wrapping_add(n);
            if i32::from(pos) == len {
                return 0;
            }
            sub = 0;
            cur = load!(cur, om_next.sle_next);
        }
        i32::MAX
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_mbuf_cmpm(
    a: *const os_mbuf,
    off_a: u16,
    b: *const os_mbuf,
    off_b: u16,
    mut len: u16,
) -> c_int {
    // SAFETY: Both chains remain live and readable; skip empty segments independently.
    unsafe {
        let (mut ia, mut ib) = (0, 0);
        let mut a = os_mbuf_off(a, off_a.into(), &raw mut ia);
        let mut b = os_mbuf_off(b, off_b.into(), &raw mut ib);
        while len != 0 {
            while !a.is_null() && ia >= load!(a, om_len) {
                a = load!(a, om_next.sle_next);
                ia = 0;
            }
            while !b.is_null() && ib >= load!(b, om_len) {
                b = load!(b, om_next.sle_next);
                ib = 0;
            }
            if a.is_null() || b.is_null() {
                return i32::MAX;
            }
            let n = (load!(a, om_len) - ia).min(load!(b, om_len) - ib).min(len);
            let rc = c::memcmp(
                load!(a, om_data).add(ia as usize).cast(),
                load!(b, om_data).add(ib as usize).cast(),
                n as _,
            );
            if rc != 0 {
                return rc;
            }
            ia += n;
            ib += n;
            len -= n;
        }
        0
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_mbuf_prepend(mut m: *mut os_mbuf, mut len: c_int) -> *mut os_mbuf {
    // SAFETY: Caller transfers ownership of the chain, including on failure. Move
    // the packet header to each new head; the old head keeps its original payload.
    unsafe {
        loop {
            let n = len.min(leading(m).into());
            store!(
                m,
                om_data,
                load!(m, om_data).wrapping_offset((n as isize).wrapping_neg())
            );
            store!(m, om_len, load!(m, om_len).wrapping_add(n as u16));
            grow_packet(m, n as u16);
            len -= n;
            if len == 0 {
                return m;
            }
            let p = if packet(m) {
                os_mbuf_get_pkthdr(
                    load!(m, om_omp),
                    load!(m, om_pkthdr_len) - size_of::<os_mbuf_pkthdr>() as u8,
                )
            } else {
                os_mbuf_get(load!(m, om_omp), 0)
            };
            if p.is_null() {
                os_mbuf_free_chain(m);
                return null_mut();
            }
            if packet(m) {
                copy_header(p, m);
                store!(m, om_pkthdr_len, 0);
            }
            store!(p, om_data, load!(p, om_data).add(trailing(p) as usize));
            store!(p, om_next.sle_next, m);
            m = p;
        }
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_mbuf_prepend_pullup(m: *mut os_mbuf, len: u16) -> *mut os_mbuf {
    // SAFETY: Both operations consume the owned input on failure.
    unsafe {
        let head = os_mbuf_prepend(m, len.into());
        if head.is_null() {
            head
        } else {
            os_mbuf_pullup(head, len)
        }
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_mbuf_copyinto(
    m: *mut os_mbuf,
    off: c_int,
    src: *const c_void,
    mut len: c_int,
) -> c_int {
    // SAFETY: Caller owns destination and supplies disjoint readable source bytes.
    // Follow the baseline's packet length update using the residual append length.
    unsafe {
        let mut sub = 0;
        let mut cur = os_mbuf_off(m, off, &raw mut sub);
        if cur.is_null() {
            return -1;
        }
        let mut src = src.cast::<u8>();
        loop {
            let n = i32::from(load!(cur, om_len) - sub).min(len);
            if n > 0 {
                copy_nonoverlapping(src, load!(cur, om_data).add(sub as usize), n as usize);
                src = src.add(n as usize);
                len -= n;
            }
            if len == 0 {
                return 0;
            }
            let next = load!(cur, om_next.sle_next);
            if next.is_null() {
                break;
            }
            cur = next;
            sub = 0;
        }
        let rc = os_mbuf_append(cur, src.cast(), len as u16);
        if rc == 0 && packet(m) {
            let h = header(m);
            store!(
                h,
                omp_len,
                i32::from(load!(h, omp_len)).max(off.wrapping_add(len)) as u16
            );
        }
        rc
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_mbuf_concat(first: *mut os_mbuf, second: *mut os_mbuf) {
    // SAFETY: Both nonempty chains are disjoint and owned. Linking transfers
    // second to first. Its packet metadata becomes ordinary leading space.
    unsafe {
        store!(last(first), om_next.sle_next, second);
        if packet(first) {
            let n = if packet(second) {
                load!(header(second), omp_len)
            } else {
                os_mbuf_len(second)
            };
            grow_packet(first, n);
        }
        store!(second, om_pkthdr_len, 0);
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_mbuf_extend(m: *mut os_mbuf, len: u16) -> *mut c_void {
    // SAFETY: A successful extension exposes uninitialized writable bytes within a
    // single block. Failure before linking a new block leaves the chain unchanged.
    unsafe {
        let pool = load!(m, om_omp);
        if len > (*pool).omp_databuf_len {
            return null_mut();
        }
        let mut tail = last(m);
        if trailing(tail) < len {
            let new = os_mbuf_get(pool, 0);
            if new.is_null() {
                return null_mut();
            }
            store!(tail, om_next.sle_next, new);
            tail = new;
        }
        let used = load!(tail, om_len);
        let out = load!(tail, om_data).add(used as usize);
        store!(tail, om_len, used.wrapping_add(len));
        grow_packet(m, len);
        out.cast()
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_mbuf_pullup(mut m: *mut os_mbuf, mut len: u16) -> *mut os_mbuf {
    // SAFETY: Own the entire input. Move bytes between distinct backing blocks.
    // Save successor before a put; on failure release both the new head and suffix.
    unsafe {
        let pool = load!(m, om_omp);
        if load!(m, om_len) >= len {
            return m;
        }
        let head;
        if u32::from(load!(m, om_len)) + u32::from(trailing(m)) >= len.into()
            && !load!(m, om_next.sle_next).is_null()
        {
            head = m;
            m = load!(m, om_next.sle_next);
            len -= load!(head, om_len);
        } else {
            if i32::from(len)
                > i32::from((*pool).omp_databuf_len) - i32::from(load!(m, om_pkthdr_len))
            {
                os_mbuf_free_chain(m);
                return null_mut();
            }
            head = os_mbuf_get(pool, 0);
            if head.is_null() {
                os_mbuf_free_chain(m);
                return null_mut();
            }
            if packet(m) {
                copy_header(head, m);
            }
        }
        let mut space = trailing(head);
        while len > 0 && !m.is_null() {
            let n = len.min(space).min(load!(m, om_len));
            let used = load!(head, om_len);
            copy_nonoverlapping(
                load!(m, om_data),
                load!(head, om_data).add(used as usize),
                n as usize,
            );
            len -= n;
            space -= n;
            store!(head, om_len, used.wrapping_add(n));
            let left = load!(m, om_len) - n;
            store!(m, om_len, left);
            if left != 0 {
                store!(m, om_data, load!(m, om_data).add(n as usize));
            } else {
                let next = load!(m, om_next.sle_next);
                os_mbuf_free(m);
                m = next;
            }
        }
        if len != 0 {
            os_mbuf_free(head);
            os_mbuf_free_chain(m);
            return null_mut();
        }
        store!(head, om_next.sle_next, m);
        head
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_mbuf_trim_front(m: *mut os_mbuf) -> *mut os_mbuf {
    // SAFETY: Only free empty nodes. Transfer the complete packet header to a
    // surviving successor only when it has sufficient reserved leading space.
    unsafe {
        if load!(m, om_len) != 0 {
            return m;
        }
        let mut cur = load!(m, om_next.sle_next);
        while !cur.is_null() && load!(cur, om_len) == 0 {
            let next = load!(cur, om_next.sle_next);
            store!(m, om_next.sle_next, next);
            os_mbuf_free(cur);
            cur = next;
        }
        let n = load!(m, om_pkthdr_len);
        if !cur.is_null() && leading(cur) >= n.into() {
            store!(cur, om_pkthdr_len, n);
            copy_nonoverlapping(storage(m), storage(cur), n as usize);
            os_mbuf_free(m);
            cur
        } else {
            m
        }
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_mbuf_widen(m: *mut os_mbuf, off: u16, len: u16) -> c_int {
    // SAFETY: Caller owns the chain. In-place gap creation is overlapping memmove.
    // Build the separate gap chain first; on failure free only that temporary chain.
    unsafe {
        let mut sub = 0;
        let edge = os_mbuf_off(m, off.into(), &raw mut sub);
        if edge.is_null() {
            return c::RUST_MYNEWT_SYS_EINVAL as i32;
        }
        let used = load!(edge, om_len);
        let src = load!(edge, om_data).add(sub as usize);
        if trailing(edge) >= len {
            copy(src, src.add(len as usize), (used - sub) as usize);
            store!(edge, om_len, used.wrapping_add(len));
            grow_packet(m, len);
            return 0;
        }
        let mut head = null_mut::<os_mbuf>();
        let mut tail = null_mut::<os_mbuf>();
        let mut rem = len;
        while rem > 0 {
            let cur = os_mbuf_get(load!(m, om_omp), 0);
            if cur.is_null() {
                os_mbuf_free_chain(head);
                return c::RUST_MYNEWT_SYS_ENOMEM as i32;
            }
            if head.is_null() {
                head = cur;
            }
            let n = rem.min(trailing(cur));
            store!(cur, om_len, n);
            rem -= n;
            if !tail.is_null() {
                store!(tail, om_next.sle_next, cur);
            }
            tail = cur;
        }
        if os_mbuf_append(tail, src.cast(), used - sub) != 0 {
            os_mbuf_free_chain(head);
            return c::RUST_MYNEWT_SYS_ENOMEM as i32;
        }
        store!(edge, om_len, sub);
        // At the pinned revision the splice uses the last *gap* block even if
        // append grew its suffix. Keep the original visible links and pool count.
        store!(tail, om_next.sle_next, load!(edge, om_next.sle_next));
        store!(edge, om_next.sle_next, head);
        grow_packet(m, len);
        0
    }
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_mbuf_pack_chains(
    m: *mut os_mbuf,
    second: *mut os_mbuf,
) -> *mut os_mbuf {
    // SAFETY: Own both chains. Relocating within one node uses memmove; between
    // disjoint nodes copy before unlink and release every fully consumed node.
    unsafe {
        if m.is_null() {
            return null_mut();
        }
        if !second.is_null() {
            os_mbuf_concat(m, second);
        }
        let mut cur = m;
        loop {
            if leading(cur) != 0 {
                let start = storage(cur).add(if packet(cur) {
                    load!(cur, om_pkthdr_len) as usize
                } else {
                    0
                });
                copy(load!(cur, om_data), start, load!(cur, om_len) as usize);
                store!(cur, om_data, start);
            }
            let mut next = load!(cur, om_next.sle_next);
            let mut rem = trailing(cur);
            while rem != 0 && !next.is_null() {
                let used = load!(cur, om_len);
                let n = rem.min(load!(next, om_len));
                copy_nonoverlapping(
                    load!(next, om_data),
                    load!(cur, om_data).add(used as usize),
                    n as usize,
                );
                store!(cur, om_len, used.wrapping_add(n));
                rem -= n;
                store!(next, om_data, load!(next, om_data).add(n as usize));
                store!(next, om_len, load!(next, om_len) - n);
                while !next.is_null() && load!(next, om_len) == 0 {
                    store!(cur, om_next.sle_next, load!(next, om_next.sle_next));
                    os_mbuf_free(next);
                    next = load!(cur, om_next.sle_next);
                }
            }
            if next.is_null() {
                break;
            }
            cur = next;
        }
        m
    }
}
