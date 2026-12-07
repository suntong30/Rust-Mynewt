// SPDX-License-Identifier: Apache-2.0
//! Optional upstream diagnostic scan over BSP-reported RAM, capped at 1024 bytes.
use crate::ffi as c;
signature!(os_stacktrace,(usize) -> ());
unsafe extern "C" {
    static __text: u8;
    static __etext: u8;
}
#[unsafe(no_mangle)]
pub unsafe extern "C" fn os_stacktrace(sp: usize) {
    // SAFETY: Fault context supplies a captured machine stack address. BSP owns
    // the static RAM map. Inspect aligned words only within a complete RAM range;
    // raw machine loads can inspect unused stack slots without treating their
    // previous contents as initialized Rust values.
    unsafe {
        let word = size_of::<usize>();
        let mut pos = sp & !(word - 1);
        let mut end = pos.wrapping_add(1024);
        let mut name = c"NA".as_ptr();
        if c::g_os_started != 0 {
            let t = c::os_sched_get_current_task();
            if !t.is_null() {
                end = end.min(c::os_task_stacktop_get(t) as usize);
                name = (*t).t_name;
            }
        }
        c::rust_mynewt_printf(c"task:%s\n".as_ptr(), name);
        while pos < end {
            let mut count = 0;
            let regions = c::hal_bsp_core_dump(&mut count);
            for i in 0..count {
                let region = regions.add(i as usize);
                let start = (*region).hbmd_start as usize;
                let size = (*region).hbmd_size as usize;
                if size >= word && pos.wrapping_sub(start) <= size - word && pos >= start {
                    let address: usize;
                    // SAFETY: A full aligned machine word is mapped. Diagnostic storage
                    // may include padding or inactive frames; obtain register bits in asm.
                    #[cfg(target_arch = "arm")]
                    core::arch::asm!("ldr {}, [{}]", out(reg) address, in(reg) pos, options(readonly,nostack,preserves_flags));
                    #[cfg(target_arch = "x86_64")]
                    core::arch::asm!("mov {}, [{}]", out(reg) address, in(reg) pos, options(readonly,nostack,preserves_flags));
                    if address >= (&raw const __text) as usize
                        && address < (&raw const __etext) as usize
                    {
                        c::rust_mynewt_printf(c" 0x%08lx: 0x%08lx\n".as_ptr(), pos, address);
                    }
                    break;
                }
            }
            pos += word;
        }
    }
}
