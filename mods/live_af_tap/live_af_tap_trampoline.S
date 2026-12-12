.syntax unified
.thumb
.section .text

/* 12-byte prologue replay of MrpwGetObject::CommandFunction in libInfraRemote.so
 *   ZV-E10 2.02/2.03: 0x1fce8000 + 0x006b3490 = 0x2039b490 (continues at 0x2039b49d)
 *   Note: original insn at +6 was `ldr r3, [pc, #0x14c]` (= 0xFFFFC002), replaced with literal load.
 */
.balign 4
.global lat_orig_cmd
.hidden lat_orig_cmd
.thumb_func
lat_orig_cmd:
    push.w {r4, r5, r6, r7, r8, sb, lr}
    sub sp, #0xc
    ldr r3, .L_lv_handle
    add r7, sp, #8
    mov r6, r0
    ldr.w pc, [pc, #0]
    .word 0x2039b49d

.balign 4
.L_lv_handle:
    .word 0xffffc002

/* 12-byte prologue replay of MrpwGetObject::DataFunction in libInfraRemote.so
 *   ZV-E10 2.02/2.03: 0x1fce8000 + 0x006b3608 = 0x2039b608 (continues at 0x2039b615)
 */
.balign 4
.global lat_orig_data
.hidden lat_orig_data
.thumb_func
lat_orig_data:
    push.w {r4, r5, r6, r7, r8, sb, sl, fp, lr}
    sub sp, #0x24
    mov sl, r3
    mov sb, r3
    add r7, sp, #0x18
    ldr.w pc, [pc, #0]
    .word 0x2039b615

/* Copied to AV-CAM 0x637806bc. Run stock slot conversion before replacing
 * its rectangle, while the slot still belongs to the ring producer. */
.balign 4
.global lat_publish_stub
.hidden lat_publish_stub
.type lat_publish_stub,%object
lat_publish_stub:
    cbz r0, .Linvalid
    cbz r1, .Linvalid
    push {r4, r5, r6, lr}
    mov r4, r0
    ldr r3, .Lconvert
    blx r3
    ldr r5, .Lcontrol
    ldr r3, [r5]
    ldr r2, .Lmagic
    cmp r3, r2
    bne .Ldone
    ldr r6, [r5, #4]
    cbz r6, .Ldone
    lsls r3, r6, #31
    bmi .Ldone
    dmb sy
    adds r5, #8
    ldm r5!, {r0-r3}
    dmb sy
    ldr r12, [r5, #-20]
    cmp r12, r6
    bne .Ldone
    str r6, [r5] /* accepted sequence, before writing the slot */
    adds r5, r4, #0x1c
    stm r5!, {r0-r3}
    movs r3, #1
    strh r3, [r4, #0x10]
.Ldone:
    pop {r4, r5, r6, pc}
.Linvalid:
    ldr.w pc, .Linvalid_target
.balign 4
.Lconvert: .word 0x63d3a109
.Lcontrol: .word 0x64565c00
.Lmagic: .word 0x5441464c
.Linvalid_target: .word 0x637ff121
.space 84 - (. - lat_publish_stub)
.size lat_publish_stub, . - lat_publish_stub

.section .note.GNU-stack,"",%progbits
