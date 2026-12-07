// SPDX-License-Identifier: Apache-2.0
//! Host-only Rust subscriber to the original C ABI. Each implementation runs
//! in its own Newt native process. Only this test library links std.
#![deny(unsafe_op_in_unsafe_fn, static_mut_refs)]
#[allow(
    dead_code,
    unused_imports,
    non_snake_case,
    non_camel_case_types,
    non_upper_case_globals
)]
mod c {
    include!(env!("MYNEWT_RUST_BINDINGS"));
}
use std::ffi::c_void;
use std::mem::{MaybeUninit, size_of};
use std::ptr::null_mut;

unsafe extern "C" {
    static mut g_os_run_list: c::os_task_list;
}

fn observe(digest: &mut u32, word: u32) {
    *digest = (*digest ^ word).wrapping_mul(16_777_619);
}

unsafe extern "C" fn unused_task(_: *mut c_void) {
    std::process::abort(); // All fixture tasks must be removed before scheduler resume.
}

fn scheduling(digest: &mut u32) {
    const N: usize = 12;
    let mut objects: Vec<_> = (0..N)
        .map(|_| Box::new(MaybeUninit::<c::os_task>::uninit()))
        .collect();
    let tasks: Vec<_> = objects.iter_mut().map(|t| t.as_mut_ptr()).collect();
    let mut stacks = vec![vec![0u64; 1024]; N];
    let mut expected: Vec<_> = (0..N).collect();
    let mut priorities: Vec<_> = (100..100 + N as u8).collect();
    let mut seed = 0x52840u32;
    // SAFETY: Boxes and aligned stack allocations remain at fixed addresses.
    // Mask native interrupts and suspend scheduling before registering any test
    // TCB. No task runs until all test TCBs have been removed from both lists.
    unsafe {
        let prior = c::os_arch_save_sr();
        c::os_sched_suspend();
        for i in 0..N {
            assert_eq!(
                c::os_task_init(
                    tasks[i],
                    c"contract".as_ptr(),
                    Some(unused_task),
                    null_mut(),
                    priorities[i],
                    c::RUST_MYNEWT_TIMEOUT_NEVER,
                    stacks[i].as_mut_ptr().cast(),
                    2048
                ),
                0
            );
        }
        for _ in 0..1024 {
            seed = seed.wrapping_mul(1_664_525).wrapping_add(1_013_904_223);
            let id = (seed >> 16) as usize % N;
            priorities[id] = 100 + (seed as u8 % 4);
            let task = tasks[id];
            (*task).t_prio = priorities[id];
            c::os_sched_resort(task);
            expected.retain(|&i| i != id);
            expected.push(id);
            expected.sort_by_key(|&i| priorities[i]);
            let mut node = g_os_run_list.tqh_first;
            let mut actual = Vec::new();
            while !node.is_null() {
                if let Some(i) = tasks.iter().position(|&task| task == node) {
                    actual.push(i);
                    observe(digest, i as u32);
                }
                node = (*node).t_os_list.tqe_next;
            }
            assert_eq!(actual, expected);
        }
        for &task in &tasks {
            assert_eq!(c::os_task_remove(task), 0);
        }
        c::os_arch_restore_sr(prior);
        c::os_sched_resume();
    }
}

fn pool_and_packets(digest: &mut u32) {
    const BLOCKS: u16 = 9;
    let size = size_of::<c::os_mbuf>() + 64;
    // Enough aligned backing for the configured C stride, including its guard.
    let mut backing = vec![0u64; (size + 32) * usize::from(BLOCKS) / 8];
    let mut storage = MaybeUninit::<c::os_mempool>::uninit();
    let mp = storage.as_mut_ptr();
    let mut descriptor = MaybeUninit::<c::os_mbuf_pool>::uninit();
    let pool = descriptor.as_mut_ptr();
    let input: Vec<u8> = (0..600).map(|i| (i % 251) as u8).collect();
    // SAFETY: All C descriptors, the nul-terminated name, the backing and
    // source/destination arrays outlive every API operation. Only pointers
    // returned by the pool are put back; no node is touched after chain free.
    unsafe {
        assert_eq!(
            c::os_mempool_init(
                mp,
                BLOCKS,
                size as u32,
                backing.as_mut_ptr().cast(),
                c"contracts".as_ptr().cast_mut()
            ),
            0
        );
        assert_eq!(c::os_mbuf_pool_init(pool, mp, size as u16, BLOCKS), 0);
        for held in 0..BLOCKS {
            let reserved: Vec<_> = (0..held).map(|_| c::os_memblock_get(mp)).collect();
            assert!(reserved.iter().all(|p| !p.is_null()));
            for len in [0, 1, 48, 63, 64, 127, 255, 511, 599] {
                let head = c::os_mbuf_get_pkthdr(pool, 0);
                assert!(!head.is_null());
                let room = 64 - size_of::<c::os_mbuf_pkthdr>();
                let expected = len.min(room + 64 * usize::from(BLOCKS - held - 1));
                let rc = c::os_mbuf_append(head, input.as_ptr().cast(), len as u16);
                assert_eq!(
                    rc,
                    if expected == len {
                        0
                    } else {
                        c::os_error_OS_ENOMEM as i32
                    }
                );
                assert_eq!(usize::from(c::os_mbuf_len(head)), expected);
                let mut out = vec![0u8; expected];
                assert_eq!(
                    c::os_mbuf_copydata(head, 0, expected as i32, out.as_mut_ptr().cast()),
                    0
                );
                assert_eq!(out, input[..expected]);
                for byte in out {
                    observe(digest, byte.into());
                }
                assert_eq!(c::os_mbuf_free_chain(head), 0);
                assert_eq!((*mp).mp_num_free, BLOCKS - held);
                observe(digest, (*mp).mp_min_free.into());
            }
            for ptr in reserved {
                assert_eq!(c::os_memblock_put(mp, ptr), 0);
            }
            assert_eq!((*mp).mp_num_free, BLOCKS);
        }
        assert_eq!((*mp).mp_min_free, 0);
        assert_eq!(c::os_mempool_unregister(mp), 0);
    }
}

#[unsafe(no_mangle)]
pub extern "C" fn rust_kernel_contracts() -> u32 {
    let mut digest = 2_166_136_261;
    scheduling(&mut digest);
    pool_and_packets(&mut digest);
    digest
}
