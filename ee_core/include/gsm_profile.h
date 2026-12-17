/*
  GSM profile record (the gsmprofile configuration, GSM_PROFILE).

  "GSM: Profile only" runs a game at its own video mode with GSM changing nothing. GSM's GS breakpoint
  traps every privileged-register write, every CSR read (also from interrupt handlers: BPC.DXE) and
  every SetGsCrt call, and gsm_profile.S keeps each DISTINCT value in this record. The launcher reserves
  it at the end of module storage and fills the header; ee_core only records into it, counts VBlanks from
  IGR's VBLANK_END handler, and on IGR exit hands the 1 KB to gsmprof.irx, which writes it unchanged to
  mc0:/RIPTGSM/<game ID>_<n>.BIN. tools/gsm_profile.py decodes it on a PC.

  Layout version 1, little-endian, GSMP_BYTES long. The GSMP_* offsets below are used by gsm_profile.S;
  the structs carry static checks against them, and tools/gsm_profile.py reads the same layout.
*/
#ifndef GSM_PROFILE_H
#define GSM_PROFILE_H

#define GSMP_MAGIC   0x504D5347 /* "GSMP" */
#define GSMP_VERSION 1
#define GSMP_BYTES   1024

/* Table sizes */
#define GSMP_CRT_MAX   4  /* distinct SetGsCrt(interlace, mode, ffmd) calls */
#define GSMP_MODE_MAX  8  /* distinct (PMODE, SMODE2, DISPLAY1, DISPLAY2) display modes */
#define GSMP_SITE_MAX  16 /* distinct (code address, register) GS write places */
#define GSMP_VALUE_MAX 10 /* distinct values of SMODE1, SRFSH, SYNCH1/2, SYNCV, DISPFB1/2 (FBP masked) */
#define GSMP_CSR_MAX   6  /* distinct (code address, width) CSR read places */

/* Header */
#define GSMP_H_MAGIC        0x00 /* u32 */
#define GSMP_H_VERSION      0x04 /* u16 */
#define GSMP_H_BYTES        0x06 /* u16 */
#define GSMP_H_GAME_ID      0x08 /* char[16] */
#define GSMP_H_RIPTOPL      0x18 /* char[24], the launcher's version */
#define GSMP_H_ROMVER       0x30 /* char[16], rom0:ROMVER */
#define GSMP_H_GS_CSR       0x40 /* u32, CSR bits 0-31 at launch: REV (16-23) and ID (24-31) tell the GS */
#define GSMP_H_COMPAT       0x44 /* u32, the game's compatibility modes */
#define GSMP_H_GSM_ENABLED  0x48 /* u8, the GSM settings stored for the game (NOT applied while profiling) */
#define GSMP_H_GSM_VMODE    0x49 /* u8 */
#define GSMP_H_GSM_HSCALE   0x4A /* u8 */
#define GSMP_H_GSM_VSCALE   0x4B /* u8 */
#define GSMP_H_GSM_XOFF     0x4C /* s16 */
#define GSMP_H_GSM_YOFF     0x4E /* s16 */
#define GSMP_H_GSM_FIELDFIX 0x50 /* u8 */
#define GSMP_H_SAVE_SLOT    0x51 /* u8, 1 + the card slot the launcher chose for the file, 0: none (nothing is saved) */
#define GSMP_H_SAVE_RUN     0x52 /* u8, the file's number, 1 to GSMP_RUNS */
#define GSMP_H_VBLANKS      0x60 /* u32, VBlanks counted while the game ran (from its first pad open) */
#define GSMP_H_GS_WRITES    0x64 /* u32, trapped GS writes: also the record's sequence clock */
#define GSMP_H_CSR_READS    0x68 /* u32 */
#define GSMP_H_OTHER        0x6C /* u32, writes to privileged registers outside PMODE..DISPLAY2 (CSR, IMR, ...) */
#define GSMP_H_OVERFLOW     0x70 /* u16, GSMP_OVF_* */
#define GSMP_H_CUR_MODE     0x72 /* u8, 1 + the mode entry in use now, 0: none */
#define GSMP_H_FLAGS        0x73 /* u8, GSMP_F_* */

#define GSMP_OVF_CRT   0x01
#define GSMP_OVF_MODE  0x02
#define GSMP_OVF_SITE  0x04
#define GSMP_OVF_VALUE 0x08
#define GSMP_OVF_CSR   0x10

#define GSMP_F_RECORDING 0x01 /* ee_core armed the record */
#define GSMP_F_VBLANK    0x02 /* the VBlank count ran (IGR's handler was installed) */
#define GSMP_F_SAVED     0x04 /* set just before the copy to the IOP */

/* Context bits (sites and CSR reads): ORed over every hit */
#define GSMP_CTX_IRQ    0x01 /* Status.EXL = 1: an INTC/DMAC handler */
#define GSMP_CTX_KERNEL 0x02 /* EXL = 0, kernel mode (a syscall) */
#define GSMP_CTX_USER   0x04 /* EXL = 0, user mode (the game's own threads) */

/* SetGsCrt calls: 16 bytes each */
#define GSMP_CRT        0x080
#define GSMP_CRT_SIZE   16
#define GSMP_C_INT      0  /* u16 */
#define GSMP_C_MODE     2  /* u16 */
#define GSMP_C_FFMD     4  /* u16 */
#define GSMP_C_COUNT    6  /* u16, 0: entry free; stops at 0xFFFF */
#define GSMP_C_FIRST    8  /* u32, GS writes before it */
#define GSMP_C_FIRST_VB 12 /* u32, VBlank of the first call */

/* Display modes: 48 bytes each */
#define GSMP_MODE       0x0C0
#define GSMP_MODE_SIZE  48
#define GSMP_M_DISPLAY1 0  /* u64 */
#define GSMP_M_DISPLAY2 8  /* u64 */
#define GSMP_M_PMODE    16 /* u16, PMODE bits 0-15 */
#define GSMP_M_SMODE2   18 /* u8 */
#define GSMP_M_WRITES   20 /* u32, 0: entry free */
#define GSMP_M_FRAMES   24 /* u32, VBlanks shown in this mode */
#define GSMP_M_FIRST    28 /* u32, sequence of the write that made it */
#define GSMP_M_LAST     32 /* u32, sequence of the last write that kept it */
#define GSMP_M_FIRST_VB 36 /* u32 */
#define GSMP_M_PC       40 /* u32, code address of the write that made it */

/* GS write places: 12 bytes each */
#define GSMP_SITE      0x240
#define GSMP_SITE_SIZE 12
#define GSMP_S_PC      0 /* u32, 0: entry free */
#define GSMP_S_REG     4 /* u8, (offset >> 4) & 15, plus 16 for the 0x12001000 page (16 = CSR, 17 = IMR) */
#define GSMP_S_CTX     5 /* u8, GSMP_CTX_* */
#define GSMP_S_STATUS  6 /* u16, COP0 Status bits 0-15 inside the trap at the first write (ERL is the trap's; EXL, KSU, IE the code's) */
#define GSMP_S_COUNT   8 /* u32 */

/* Other register values: 16 bytes each */
#define GSMP_VALUE      0x300
#define GSMP_VALUE_SIZE 16
#define GSMP_V_VALUE    0  /* u64, DISPFB with FBP (bits 0-8) cleared, so page flips are one value */
#define GSMP_V_REG      8  /* u8, as GSMP_S_REG */
#define GSMP_V_COUNT    12 /* u32, 0: entry free */

/* CSR read places: 16 bytes each */
#define GSMP_CSR        0x3A0
#define GSMP_CSR_SIZE   16
#define GSMP_R_PC       0  /* u32, 0: entry free */
#define GSMP_R_WIDTH    4  /* u8, load kind: 0 lb, 1 lbu, 2 lh, 3 lhu, 4 lw/lwl/lwr, 5 lwu, 6 ld/ldl/ldr, 7 lq */
#define GSMP_R_CTX      5  /* u8, GSMP_CTX_* */
#define GSMP_R_STATUS   6  /* u16, as GSMP_S_STATUS, at the first read */
#define GSMP_R_COUNT    8  /* u32 */
#define GSMP_R_FIRST_VB 12 /* u32 */

#ifndef __ASSEMBLER__
#include <tamtypes.h>
#include <stddef.h>

typedef struct
{
    u16 interlace, mode, ffmd, count;
    u32 first_seq, first_vblank;
} gsmp_crt_t;

typedef struct
{
    u64 display1, display2;
    u16 pmode;
    u8 smode2, pad0;
    u32 writes, frames, first_seq, last_seq, first_vblank, pc, pad1;
} gsmp_mode_t;

typedef struct
{
    u32 pc;
    u8 reg, ctx;
    u16 status;
    u32 count;
} gsmp_site_t;

typedef struct
{
    u64 value;
    u8 reg, pad[3];
    u32 count;
} gsmp_value_t;

typedef struct
{
    u32 pc;
    u8 width, ctx;
    u16 status;
    u32 count, first_vblank;
} gsmp_csr_t;

typedef struct
{
    u32 magic;
    u16 version, bytes;
    char game_id[16];
    char riptopl[24];
    char romver[16];
    u32 gs_csr;
    u32 compat;
    u8 gsm_enabled, gsm_vmode, gsm_hscale, gsm_vscale;
    s16 gsm_xoff, gsm_yoff;
    u8 gsm_fieldfix, save_slot, save_run, pad0[13];
    u32 vblanks, gs_writes, csr_reads, other;
    u16 overflow;
    u8 cur_mode, flags;
    u32 pad1[3];
    gsmp_crt_t crt[GSMP_CRT_MAX];
    gsmp_mode_t mode[GSMP_MODE_MAX];
    gsmp_site_t site[GSMP_SITE_MAX];
    gsmp_value_t value[GSMP_VALUE_MAX];
    gsmp_csr_t csr[GSMP_CSR_MAX];
} __attribute__((aligned(64))) gsm_profile_t;

#define GSMP_CHECK(cond)          typedef char gsmp_check_##__LINE__[(cond) ? 1 : -1]
#define GSMP_CHECK_AT(line, cond) typedef char gsmp_check_##line[(cond) ? 1 : -1]
GSMP_CHECK_AT(1, sizeof(gsm_profile_t) == GSMP_BYTES);
GSMP_CHECK_AT(2, offsetof(gsm_profile_t, gs_csr) == GSMP_H_GS_CSR);
GSMP_CHECK_AT(3, offsetof(gsm_profile_t, gsm_fieldfix) == GSMP_H_GSM_FIELDFIX);
GSMP_CHECK_AT(4, offsetof(gsm_profile_t, vblanks) == GSMP_H_VBLANKS);
GSMP_CHECK_AT(5, offsetof(gsm_profile_t, overflow) == GSMP_H_OVERFLOW);
GSMP_CHECK_AT(6, offsetof(gsm_profile_t, flags) == GSMP_H_FLAGS);
GSMP_CHECK_AT(7, offsetof(gsm_profile_t, crt) == GSMP_CRT && sizeof(gsmp_crt_t) == GSMP_CRT_SIZE);
GSMP_CHECK_AT(8, offsetof(gsm_profile_t, mode) == GSMP_MODE && sizeof(gsmp_mode_t) == GSMP_MODE_SIZE);
GSMP_CHECK_AT(9, offsetof(gsm_profile_t, site) == GSMP_SITE && sizeof(gsmp_site_t) == GSMP_SITE_SIZE);
GSMP_CHECK_AT(10, offsetof(gsm_profile_t, value) == GSMP_VALUE && sizeof(gsmp_value_t) == GSMP_VALUE_SIZE);
GSMP_CHECK_AT(11, offsetof(gsm_profile_t, csr) == GSMP_CSR && sizeof(gsmp_csr_t) == GSMP_CSR_SIZE);
GSMP_CHECK_AT(12, offsetof(gsmp_mode_t, frames) == GSMP_M_FRAMES && offsetof(gsmp_mode_t, pc) == GSMP_M_PC);
GSMP_CHECK_AT(15, offsetof(gsmp_site_t, status) == GSMP_S_STATUS && offsetof(gsmp_csr_t, status) == GSMP_R_STATUS);
GSMP_CHECK_AT(14, offsetof(gsm_profile_t, save_slot) == GSMP_H_SAVE_SLOT && offsetof(gsm_profile_t, save_run) == GSMP_H_SAVE_RUN);
GSMP_CHECK_AT(13, offsetof(gsmp_mode_t, smode2) == GSMP_M_SMODE2 && offsetof(gsmp_csr_t, first_vblank) == GSMP_R_FIRST_VB);
#undef GSMP_CHECK
#undef GSMP_CHECK_AT

#define GSMP_RUNS 9 /* files kept per game: <ID>_1.BIN .. <ID>_9.BIN; with all nine taken, _9 is written again */

/* The file's path: "mcN:/RIPTGSM/" + the game ID (letters, digits, '_' and '.'; anything else becomes '_') + "_n.BIN".
   path needs 40 bytes. Shared by the launcher, which picks the slot and number, and gsmprof.irx, which writes it. */
static inline int gsmp_card_path(char *path, int slot, const char *id, int run)
{
    static const char dir[] = "mc0:/RIPTGSM/";
    int len = 0, i;

    for (i = 0; dir[i] != '\0'; i++)
        path[len++] = dir[i];
    path[2] = (char)('0' + slot);
    for (i = 0; i < 15 && id[i] != '\0'; i++) {
        char c = id[i];
        int ok = (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_' || c == '.';
        path[len++] = ok ? c : '_';
    }
    if (i == 0) {
        static const char none[] = "UNKNOWN";
        for (i = 0; none[i] != '\0'; i++)
            path[len++] = none[i];
    }
    path[len++] = '_';
    path[len++] = (char)('0' + run);
    path[len++] = '.';
    path[len++] = 'B';
    path[len++] = 'I';
    path[len++] = 'N';
    path[len] = '\0';
    return len;
}
#endif

#endif
