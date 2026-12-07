/* SPDX-License-Identifier: Apache-2.0 */
/* The stable Linux sysroot ships an unwind-enabled libcore. In this panic=abort
 * kernel only that archive's exception tables reference rust_eh_personality. */
SECTIONS {
    /DISCARD/ : {
        *librust_mynewt_core.a:*(.eh_frame .eh_frame.* .gcc_except_table .gcc_except_table.* .data.DW.ref.rust_eh_personality)
    }
} INSERT BEFORE .eh_frame;
