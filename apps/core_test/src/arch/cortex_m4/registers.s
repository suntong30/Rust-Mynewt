/* SPDX-License-Identifier: Apache-2.0 */
.syntax unified
.thumb
.section .text.core_saved_registers,"ax",%progbits
.thumb_func
.global core_saved_registers
.type core_saved_registers,%function
core_saved_registers:
    push {r4-r11,lr}
    sub sp, #4
    movs r4, #4
    movs r5, #5
    movs r6, #6
    movs r7, #7
    mov.w r8, #8
    mov.w r9, #9
    mov.w r10, #10
    mov.w r11, #11
    movs r0, #2
    bl os_time_delay
    movs r0, #0
    cmp r4, #4
    bne 1f
    cmp r5, #5
    bne 1f
    cmp r6, #6
    bne 1f
    cmp r7, #7
    bne 1f
    cmp r8, #8
    bne 1f
    cmp r9, #9
    bne 1f
    cmp r10, #10
    bne 1f
    cmp r11, #11
    bne 1f
    movs r0, #1
1:  add sp, #4
    pop {r4-r11,pc}
.size core_saved_registers, .-core_saved_registers
