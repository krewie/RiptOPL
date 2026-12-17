#
# GSM "Profile only" recorder (the gsmprofile configuration, GSM_PROFILE). Included by gsm_engine.S.
#
# Profile mode runs GSM as the passive tracker (TRACK_ONLY = 1: every value goes to the GS unchanged) with
# PROFILE = 1 on top, which makes the engine call these routines. They keep each DISTINCT value in the record
# GSMProfBuf points to (ee_core/include/gsm_profile.h). They never change what the game writes or reads.
#
# Only these routines write the record while the game runs. The VBlank count lives apart (GSMProfVblanks and
# gsm_api.c's per-mode frame counts) and goes into the record when it is saved: GSHandler runs with Status.ERL set,
# where the user segment is accessed uncached, so the record and a cached C writer must never share a cache line.
#
# profile_write and profile_csr run inside GSHandler. They may use $v1, $t3-$t9 and $s5-$s7 only (the handler
# restores all of those on exit) and must keep $v0, $a1, $a3, $s0-$s4 and $k0, which the handler uses after them.
# profile_setgscrt runs in Hook_SetGsCrt (the SetGsCrt syscall) and keeps $a0-$a2 for the real SetGsCrt.
#

.data
.p2align 2
.globl GSMProfBuf
GSMProfBuf:         .word  0                        # the record, or 0: not recording
.globl GSMProfVblanks
GSMProfVblanks:     .word  0                        # VBlanks so far (gsm_api.c GSMProfile_OnVblank), read here only

.text

# t3 = code address of the trapped instruction (ErrorEPC, +4 in a branch delay slot);
# t4 = GSMP_CTX_* for the code that made the access. GSHandler runs as a level 2 (debug) exception,
# which sets Status.ERL and leaves Status.EXL and KSU as the interrupted code had them.
.macro PROFILE_PC_CTX
    mfc0    $t3, $13                                # Cause
    srl     $t3, $t3, 30
    andi    $t3, $t3, 1                             # BD2
    sll     $t3, $t3, 2
    mfc0    $t4, $30                                # ErrorEPC
    addu    $t3, $t3, $t4                           # t3 = pc
    mfc0    $t4, $12                                # Status
    andi    $t9, $t4, 0x2                           # EXL
    bnez    $t9, 91f
    addiu   $t9, $zero, GSMP_CTX_IRQ                # (delay slot) EXL: an interrupt or exception handler
    andi    $t4, $t4, 0x18                          # KSU
    beqz    $t4, 91f
    addiu   $t9, $zero, GSMP_CTX_KERNEL             # (delay slot) kernel mode
    addiu   $t9, $zero, GSMP_CTX_USER
91:
    move    $t4, $t9
.endm

#
# profile_write: v0 = register offset from GS_BASE, a1 = the value written, s0 = GSMSourceGSRegs.
#
.ent profile_write
profile_write:
    lw      $s5, GSMProfBuf
    beqz    $s5, pw_done
    nop
    lw      $s6, GSMP_H_GS_WRITES($s5)
    addiu   $s6, $s6, 1
    sw      $s6, GSMP_H_GS_WRITES($s5)              # s6 = this write's sequence number

    PROFILE_PC_CTX

    srl     $t5, $v0, 4
    andi    $t5, $t5, 0xF
    srl     $t6, $v0, 8
    andi    $t6, $t6, 0x10
    or      $t5, $t5, $t6                           # t5 = register: 0-15 privileged page, 16-31 CSR page

    # -- the write place (code address, register) --
    addiu   $t6, $zero, 14                          # BGCOLOR: only RiptOPL's Debug Colors write it, and they would
    beq     $t5, $t6, pw_site_done                  # fill the table the game's places need
    nop
    addiu   $t6, $s5, GSMP_SITE
    addiu   $t7, $zero, GSMP_SITE_MAX
pw_site_loop:
    lw      $t8, GSMP_S_PC($t6)
    beqz    $t8, pw_site_new
    nop
    bne     $t8, $t3, pw_site_next
    nop
    lbu     $t8, GSMP_S_REG($t6)
    bne     $t8, $t5, pw_site_next
    nop
    lw      $t8, GSMP_S_COUNT($t6)
    addiu   $t8, $t8, 1
    sw      $t8, GSMP_S_COUNT($t6)
    lbu     $t8, GSMP_S_CTX($t6)
    or      $t8, $t8, $t4
    b       pw_site_done
    sb      $t8, GSMP_S_CTX($t6)
pw_site_next:
    addiu   $t7, $t7, -1
    bnez    $t7, pw_site_loop
    addiu   $t6, $t6, GSMP_SITE_SIZE
    lhu     $t8, GSMP_H_OVERFLOW($s5)
    ori     $t8, $t8, GSMP_OVF_SITE
    b       pw_site_done
    sh      $t8, GSMP_H_OVERFLOW($s5)
pw_site_new:
    sw      $t3, GSMP_S_PC($t6)
    sb      $t5, GSMP_S_REG($t6)
    sb      $t4, GSMP_S_CTX($t6)
    mfc0    $t8, $12                                # Status as the trap sees it: the raw evidence behind ctx
    sh      $t8, GSMP_S_STATUS($t6)
    addiu   $t8, $zero, 1
    sw      $t8, GSMP_S_COUNT($t6)
pw_site_done:

    # -- PMODE .. DISPLAY2 (offsets 0x00-0xA0) are recorded by value, the rest only counted --
    sltiu   $t6, $v0, GS_DISPLAY2 + 1
    beqz    $t6, pw_other
    andi    $t6, $v0, 0xF
    bnez    $t6, pw_other
    srl     $t6, $v0, 1                             # (delay slot) the shadow's offset: GS offset / 2
    addu    $t6, $s0, $t6
    sd      $a1, 0($t6)                             # keep GSMSourceGSRegs current for the mode below

    addiu   $t6, $zero, 0x505                       # PMODE (0), SMODE2 (2), DISPLAY1 (8), DISPLAY2 (10)
    srlv    $t6, $t6, $t5
    andi    $t6, $t6, 1
    bnez    $t6, pw_mode
    nop

    # -- SMODE1, SRFSH, SYNCH1/2, SYNCV, DISPFB1/2: distinct values --
    move    $t7, $a1
    addiu   $t6, $t5, -7                            # DISPFB1
    beqz    $t6, pw_fb
    addiu   $t6, $t5, -9                            # DISPFB2
    bnez    $t6, pw_value
    nop
pw_fb:
    addiu   $t6, $zero, -512                        # ~0x1FF: drop FBP, so double buffering is one value
    and     $t7, $t7, $t6
pw_value:
    addiu   $t6, $s5, GSMP_VALUE
    addiu   $t8, $zero, GSMP_VALUE_MAX
pw_value_loop:
    lw      $t9, GSMP_V_COUNT($t6)
    beqz    $t9, pw_value_new
    nop
    lbu     $t9, GSMP_V_REG($t6)
    bne     $t9, $t5, pw_value_next
    nop
    ld      $t9, GSMP_V_VALUE($t6)
    bne     $t9, $t7, pw_value_next
    nop
    lw      $t9, GSMP_V_COUNT($t6)
    addiu   $t9, $t9, 1
    b       pw_done
    sw      $t9, GSMP_V_COUNT($t6)
pw_value_next:
    addiu   $t8, $t8, -1
    bnez    $t8, pw_value_loop
    addiu   $t6, $t6, GSMP_VALUE_SIZE
    lhu     $t9, GSMP_H_OVERFLOW($s5)
    ori     $t9, $t9, GSMP_OVF_VALUE
    b       pw_done
    sh      $t9, GSMP_H_OVERFLOW($s5)
pw_value_new:
    sd      $t7, GSMP_V_VALUE($t6)
    sb      $t5, GSMP_V_REG($t6)
    addiu   $t9, $zero, 1
    b       pw_done
    sw      $t9, GSMP_V_COUNT($t6)

    # -- the display mode: (PMODE, SMODE2, DISPLAY1, DISPLAY2) as the shadows hold them now --
pw_mode:
    lhu     $t7, Source_PMODE($s0)
    lbu     $t8, Source_SMODE2($s0)
    ld      $t9, Source_DISPLAY1($s0)
    ld      $s7, Source_DISPLAY2($s0)
    addiu   $t6, $s5, GSMP_MODE
    move    $t5, $zero                              # t5 = entry index
pw_mode_loop:
    lw      $v1, GSMP_M_WRITES($t6)
    beqz    $v1, pw_mode_new
    nop
    lhu     $v1, GSMP_M_PMODE($t6)
    bne     $v1, $t7, pw_mode_next
    nop
    lbu     $v1, GSMP_M_SMODE2($t6)
    bne     $v1, $t8, pw_mode_next
    nop
    ld      $v1, GSMP_M_DISPLAY1($t6)
    bne     $v1, $t9, pw_mode_next
    nop
    ld      $v1, GSMP_M_DISPLAY2($t6)
    bne     $v1, $s7, pw_mode_next
    nop
    lw      $v1, GSMP_M_WRITES($t6)
    addiu   $v1, $v1, 1
    sw      $v1, GSMP_M_WRITES($t6)
    b       pw_mode_current
    sw      $s6, GSMP_M_LAST($t6)
pw_mode_next:
    addiu   $t5, $t5, 1
    sltiu   $v1, $t5, GSMP_MODE_MAX
    bnez    $v1, pw_mode_loop
    addiu   $t6, $t6, GSMP_MODE_SIZE
    lhu     $v1, GSMP_H_OVERFLOW($s5)
    ori     $v1, $v1, GSMP_OVF_MODE
    sh      $v1, GSMP_H_OVERFLOW($s5)
    b       pw_done
    sb      $zero, GSMP_H_CUR_MODE($s5)             # (delay slot) a mode not in the table: frames go uncounted
pw_mode_new:
    sd      $t9, GSMP_M_DISPLAY1($t6)
    sd      $s7, GSMP_M_DISPLAY2($t6)
    sh      $t7, GSMP_M_PMODE($t6)
    sb      $t8, GSMP_M_SMODE2($t6)
    addiu   $v1, $zero, 1
    sw      $v1, GSMP_M_WRITES($t6)
    sw      $zero, GSMP_M_FRAMES($t6)
    sw      $s6, GSMP_M_FIRST($t6)
    sw      $s6, GSMP_M_LAST($t6)
    lw      $v1, GSMProfVblanks
    sw      $v1, GSMP_M_FIRST_VB($t6)
    sw      $t3, GSMP_M_PC($t6)
pw_mode_current:
    addiu   $v1, $t5, 1
    b       pw_done
    sb      $v1, GSMP_H_CUR_MODE($s5)

pw_other:
    lw      $t6, GSMP_H_OTHER($s5)
    addiu   $t6, $t6, 1
    sw      $t6, GSMP_H_OTHER($s5)
pw_done:
    jr      $ra
    nop
.end profile_write

#
# profile_csr: a CSR read. k0 = the load kind (0 lb .. 7 lq, as have_some_read sets it). The value the
# game gets is untouched: the caller goes on to not_wanted_reg_read.
#
.ent profile_csr
profile_csr:
    lw      $s5, GSMProfBuf
    beqz    $s5, pc_done
    nop
    lw      $t6, GSMP_H_CSR_READS($s5)
    addiu   $t6, $t6, 1
    sw      $t6, GSMP_H_CSR_READS($s5)

    PROFILE_PC_CTX

    addiu   $t6, $s5, GSMP_CSR
    addiu   $t8, $zero, GSMP_CSR_MAX
pc_loop:
    lw      $t9, GSMP_R_PC($t6)
    beqz    $t9, pc_new
    nop
    bne     $t9, $t3, pc_next
    nop
    lbu     $t9, GSMP_R_WIDTH($t6)
    bne     $t9, $k0, pc_next
    nop
    lw      $t9, GSMP_R_COUNT($t6)
    addiu   $t9, $t9, 1
    sw      $t9, GSMP_R_COUNT($t6)
    lbu     $t9, GSMP_R_CTX($t6)
    or      $t9, $t9, $t4
    b       pc_done
    sb      $t9, GSMP_R_CTX($t6)
pc_next:
    addiu   $t8, $t8, -1
    bnez    $t8, pc_loop
    addiu   $t6, $t6, GSMP_CSR_SIZE
    lhu     $t9, GSMP_H_OVERFLOW($s5)
    ori     $t9, $t9, GSMP_OVF_CSR
    b       pc_done
    sh      $t9, GSMP_H_OVERFLOW($s5)
pc_new:
    sw      $t3, GSMP_R_PC($t6)
    sb      $k0, GSMP_R_WIDTH($t6)
    sb      $t4, GSMP_R_CTX($t6)
    mfc0    $t9, $12                                # Status as the trap sees it
    sh      $t9, GSMP_R_STATUS($t6)
    addiu   $t9, $zero, 1
    sw      $t9, GSMP_R_COUNT($t6)
    lw      $t9, GSMProfVblanks
    sw      $t9, GSMP_R_FIRST_VB($t6)
pc_done:
    jr      $ra
    nop
.end profile_csr

#
# profile_setgscrt: a0 = interlace, a1 = mode, a2 = ffmd, as the game called SetGsCrt.
#
.ent profile_setgscrt
profile_setgscrt:
    lw      $t3, GSMProfBuf
    beqz    $t3, ps_done
    nop
    andi    $t5, $a0, 0xFFFF
    andi    $t6, $a1, 0xFFFF
    andi    $t7, $a2, 0xFFFF
    addiu   $t4, $t3, GSMP_CRT
    addiu   $t8, $zero, GSMP_CRT_MAX
ps_loop:
    lhu     $t9, GSMP_C_COUNT($t4)
    beqz    $t9, ps_new
    nop
    lhu     $t9, GSMP_C_INT($t4)
    bne     $t9, $t5, ps_next
    nop
    lhu     $t9, GSMP_C_MODE($t4)
    bne     $t9, $t6, ps_next
    nop
    lhu     $t9, GSMP_C_FFMD($t4)
    bne     $t9, $t7, ps_next
    nop
    lhu     $t9, GSMP_C_COUNT($t4)
    addiu   $t9, $t9, 1
    andi    $v1, $t9, 0xFFFF                        # wraps to 0 past 0xFFFF: keep 0xFFFF (0 means a free entry)
    beqz    $v1, ps_done
    nop
    b       ps_done
    sh      $t9, GSMP_C_COUNT($t4)
ps_next:
    addiu   $t8, $t8, -1
    bnez    $t8, ps_loop
    addiu   $t4, $t4, GSMP_CRT_SIZE
    lhu     $t9, GSMP_H_OVERFLOW($t3)
    ori     $t9, $t9, GSMP_OVF_CRT
    b       ps_done
    sh      $t9, GSMP_H_OVERFLOW($t3)
ps_new:
    sh      $t5, GSMP_C_INT($t4)
    sh      $t6, GSMP_C_MODE($t4)
    sh      $t7, GSMP_C_FFMD($t4)
    addiu   $t9, $zero, 1
    sh      $t9, GSMP_C_COUNT($t4)
    lw      $t9, GSMP_H_GS_WRITES($t3)
    sw      $t9, GSMP_C_FIRST($t4)
    lw      $t9, GSMProfVblanks
    sw      $t9, GSMP_C_FIRST_VB($t4)
ps_done:
    jr      $ra
    nop
.end profile_setgscrt
