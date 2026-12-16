/*
#
# Graphics Synthesizer Mode Selector (a.k.a. GSM) - Force (set and keep) a GS Mode, then load & exec a PS2 ELF
#-------------------------------------------------------------------------------------------------------------
# Copyright 2009, 2010, 2011 doctorxyz & dlanor
# Copyright 2011, 2012 doctorxyz, SP193 & reprep
# Copyright 2013 Bat Rastard
# Copyright 2014, 2015, 2016 doctorxyz
# Licenced under Academic Free License version 2.0
# Review LICENSE file for further details.
#
*/

#include <tamtypes.h>
#include <kernel.h>
#include <syscallnr.h>

#include "gsm_api.h"
#include "dve_reg.h"
#ifdef GSM_PROFILE
#include "gsm_profile.h"
#endif

#define MAKE_J(func) (u32)((0x02 << 26) | (((u32)func) / 4)) // Jump (MIPS instruction)
#define NOP          0x00000000                              // No Operation (MIPS instruction)

extern void (*Old_SetGsCrt)(short int interlace, short int mode, short int ffmd);

// Taken from gsKit
// NTSC
#define GS_MODE_NTSC      0x02
// PAL
#define GS_MODE_PAL       0x03
// GSM-synthetic forced-1080p mode. NOT a gsKit/ROM mode -- the BIOS has no SetGsCrt case for it, which
// is why the engine programs its raster itself (DTV_1080P). Kept in sync with the same value in
// ee_core/include/gsm_defines.h (asm) and include/renderman.h (EE C).
#define GS_MODE_DTV_1080P 0x54

struct GSMDestSetGsCrt
{
    s16 interlace;
    s16 mode;
    s16 ffmd;
} __attribute__((packed));

struct GSMDestGSRegs
{
    u64 pmode;
    u64 smode1;
    u64 smode2;
    u64 srfsh;
    u64 synch1;
    u64 synch2;
    u64 syncv;
    u64 dispfb1;
    u64 display1;
    u64 dispfb2;
    u64 display2;
} __attribute__((packed));

struct GSMFlags
{
    u32 dx_offset;
    u32 dy_offset;
    u8 ADAPTATION_fix;
    u8 PMODE_fix;
    u8 SMODE1_fix;
    u8 SMODE2_fix;
    u8 SRFSH_fix;
    u8 SYNCH_fix;
    u8 SYNCV_fix;
    u8 DISPFB_fix;
    u8 DISPLAY_fix;
    u8 FIELD_fix;
    u8 gs576P_param;
    u8 track_only;
    u8 h_scale;
    u8 v_scale;
    u8 profile; // gsm_defines.h PROFILE: "GSM: Profile only" (GSM_PROFILE builds; 0 in every other build)
} __attribute__((packed));

extern struct GSMDestSetGsCrt GSMDestSetGsCrt;
extern struct GSMDestGSRegs GSMDestGSRegs;
extern struct GSMFlags GSMFlags;

extern void Hook_SetGsCrt();
extern void GSHandler();

static unsigned int KSEG_backup[2]; // Copies of the original words at 0x80000100 and 0x80000104.

/* Update GSM params */
/*-------------------*/
/*-------------------*/
// Update parameters to be enforced by Hook_SetGsCrt syscall hook and GSHandler service routine functions
void UpdateGSMParams(s16 interlace, s16 mode, s16 ffmd, u64 display, u64 syncv, u64 smode2, u32 dx_offset, u32 dy_offset, int k576p_fix, int kGsDxDyOffsetSupported, int FIELD_fix, u8 h_scale, u8 v_scale)
{
    unsigned int hvParam = GetGsVParam();
    // Initialised: _GetGsDxDyOffset() below is a ROM syscall and only writes these out-params for
    // modes the BIOS actually implements. A GSM-synthetic mode has no ROM case, so the ROM can leave
    // them untouched -- reading them uninitialised would add stack garbage to the raster origin.
    int gs_DH = 0, gs_DW = 0, gs_DY = 0, gs_DX = 0;

    GSMDestSetGsCrt.interlace = interlace;
    GSMDestSetGsCrt.mode = mode;
    GSMDestSetGsCrt.ffmd = ffmd;

    GSMDestGSRegs.smode2 = (u8)smode2;
    GSMDestGSRegs.display1 = (u64)display;
    GSMDestGSRegs.display2 = (u64)display;
    GSMDestGSRegs.syncv = (u64)syncv;

    GSMFlags.dx_offset = (u32)dx_offset; // X-axis offset -> Use it only when automatic adaptations formulas don't suffice
    GSMFlags.dy_offset = (u32)dy_offset; // Y-axis offset -> Use it only when automatic adaptations formulas don't suffice

    GSMFlags.h_scale = h_scale;
    GSMFlags.v_scale = v_scale;
    
    // 0 = Off, 1 = On
    GSMFlags.ADAPTATION_fix = 1; // Default = 1 = On
    GSMFlags.PMODE_fix = 0;      // Default = 0 = Off
    GSMFlags.SMODE1_fix = 0;     // Default = 0 = Off
    GSMFlags.SMODE2_fix = 1;     // Default = 1 = On
    GSMFlags.SRFSH_fix = 0;      // Default = 0 = Off
    GSMFlags.SYNCH_fix = 0;      // Default = 0 = Off
    GSMFlags.SYNCV_fix = 0;      // Default = 0 = Off
    GSMFlags.DISPFB_fix = 1;     // Default = 1 = On
    GSMFlags.DISPLAY_fix = 1;    // Default = 1 = On
    GSMFlags.FIELD_fix = (FIELD_fix ? (1 << 2) : 0);
    GSMFlags.gs576P_param = (k576p_fix ? (1 << 1) : 0) | (hvParam & 1);

    // GS_MODE_DTV_1080P (0x54) is GSM-synthetic -- the BIOS has no case for it (that is exactly why we
    // program its raster ourselves), so asking the ROM for its DX/DY offset is meaningless. The
    // pre-rewrite engine, whose 1080p worked on hardware, made no such call for it at all.
    if (kGsDxDyOffsetSupported && mode != GS_MODE_DTV_1080P && (!(mode >= GS_MODE_NTSC && mode <= GS_MODE_PAL))) {
        _GetGsDxDyOffset(mode, &gs_DX, &gs_DY, &gs_DW, &gs_DH);
        GSMFlags.dx_offset += gs_DX;
        GSMFlags.dy_offset += gs_DY;
    }
}

/*------------------------------------------------------------------*/
/* Replace SetGsCrt in kernel. (Graphics Synthesizer Mode Selector) */
/*------------------------------------------------------------------*/
static inline void Install_Hook_SetGsCrt(void)
{
    Old_SetGsCrt = GetSyscallHandler(__NR_SetGsCrt);
    SetSyscall(__NR_SetGsCrt, Hook_SetGsCrt);
}

/*-----------------------------------------------------------------*/
/* Restore original SetGsCrt. (Graphics Synthesizer Mode Selector) */
/*-----------------------------------------------------------------*/
static inline void Remove_Hook_SetGsCrt(void)
{
    SetSyscall(__NR_SetGsCrt, Old_SetGsCrt);
}

/*----------------------------------------------------------------------------------------------------*/
/* Install Display Handler in place of the Core Debug Exception Handler (V_DEBUG handler)             */
/* Exception Vector Address for Debug Level 2 Exception when Stadus.DEV bit is 0 (normal): 0x80000100 */
/* 'Level 2' is a generalization of Error Level (from previous MIPS processors)                       */
/* When this exception is recognized, control is transferred to the applicable service routine;       */
/* in our case the service routine is 'GSHandler'!                                                    */
/*----------------------------------------------------------------------------------------------------*/
static void Install_GSHandler(void)
{
    DI();
    ee_kmode_enter();

    KSEG_backup[0] = *(volatile u32 *)0x80000100;
    KSEG_backup[1] = *(volatile u32 *)0x80000104;

    *(volatile u32 *)0x80000100 = MAKE_J((int)GSHandler);
    *(volatile u32 *)0x80000104 = NOP;
    ee_kmode_exit();

    // Set Data Address Write Breakpoint
    // Trap writes to GS registers, so as to control their values
    Enable_GSBreakpoint();
    EI();

    FlushCache(0);
    FlushCache(2);
}

static void Remove_GSHandler(void)
{
    DI();

    Disable_GSBreakpoint();

    // Restore the original stuff at the level 2 exception handler.
    ee_kmode_enter();
    *(volatile u32 *)0x80000100 = KSEG_backup[0];
    *(volatile u32 *)0x80000104 = KSEG_backup[1];
    ee_kmode_exit();
    EI();

    FlushCache(0);
    FlushCache(2);
}

/*-------------------------------------------*/
/* Enable Graphics Synthesizer Mode Selector */
/*-------------------------------------------*/
void EnableGSM(void)
{
    GSMFlags.track_only = 0;
    // Install Hook SetGsCrt
    Install_Hook_SetGsCrt();
    // Install Display Handler
    Install_GSHandler();
}

/*--------------------------------------------*/
/* Disable Graphics Synthesizer Mode Selector */
/*--------------------------------------------*/
void DisableGSM(void)
{
    // Remove Hook SetGsCrt
    Remove_Hook_SetGsCrt();
    // Remove Display Handler
    Remove_GSHandler();
}

/*--------------------------------------------*/
/* Set up the DVE for 576P mode               */
/*--------------------------------------------*/
void setdve_576P(void)
{ // The parameters are exactly the same as the 480P mode's. Regardless of the model, GS revision or region.
    dve_prepare_bus();

    dve_set_reg(0x77, 0x11);
    dve_set_reg(0x93, 0x01);
    dve_set_reg(0x91, 0x02);
}

/* RetroAchievements cards and the in-game menu (igrmenu.c) need the framebuffer values that games write to the
   GS, but PMODE/DISPFB are not readable reliably on real hardware. Reuse
   GSM's proven write trap in a strictly observational mode. Hook_SetGsCrt
   is kept so games that disable debug breakpoints cannot permanently stop
   tracking; TRACK_ONLY makes that hook pass the original arguments through. */
void EnableGSTracker(void)
{
    GSMFlags.track_only = 1;
    Install_Hook_SetGsCrt();
    Install_GSHandler();
}

void DisableGSTracker(void)
{
    Remove_Hook_SetGsCrt();
    Remove_GSHandler();
    GSMFlags.track_only = 0;
}

#ifdef GSM_PROFILE
/* "GSM: Profile only" (the gsmprofile configuration): the tracker above, plus the recorder in gsm_profile.S.
   The game's GS writes and SetGsCrt calls pass through unchanged (TRACK_ONLY); PROFILE adds read trapping
   with DXE, so CSR reads from interrupt handlers are seen too, and records each distinct value into the record
   the launcher reserved (ee_core/include/gsm_profile.h). FIELD Flipping stays off: nothing is emulated. */
extern gsm_profile_t *GSMProfBuf;

void EnableGSProfiler(void *record)
{
    gsm_profile_t *p = (gsm_profile_t *)record;

    if (p == NULL || p->magic != GSMP_MAGIC || p->version != GSMP_VERSION)
        return; // no record from the launcher: run the game untouched
    p->flags |= GSMP_F_RECORDING;
    FlushCache(0); // the launcher's header and this flag to memory: from here on only the trap handler writes it
    GSMProfBuf = p;
    GSMFlags.FIELD_fix = 0;
    GSMFlags.track_only = 1;
    GSMFlags.profile = 1;
    Install_Hook_SetGsCrt();
    Install_GSHandler();
}

/* From IGR's VBLANK_END handler, the moment the reset combo is seen: the trap goes off before that handler stops
   DMA and polls the GS CSR, and before ResetEE, so nothing of the reset runs through GSHandler. The record is
   complete by then; DisableGSProfiler restores the vector later, as before. Kernel mode only (BPC is COP0). */
void GSMProfile_Stop(void)
{
    if (GSMFlags.profile)
        Disable_GSBreakpoint();
}

void DisableGSProfiler(void)
{
    if (!GSMFlags.profile)
        return;
    Remove_Hook_SetGsCrt();
    Remove_GSHandler();
    GSMFlags.profile = 0;
    GSMFlags.track_only = 0;
}

/* From IGR's VBLANK_END handler (padhook.c), once a frame. The counts stay out of the record until it is saved
   (GSMProfile_Write): the trap handler writes the record with Status.ERL set, which accesses the user segment
   uncached, so C must not keep cached copies of the record's lines. cur_mode is read through the uncached mirror. */
extern u32 GSMProfVblanks;
u32 GSMProfFrames[GSMP_MODE_MAX];

void GSMProfile_OnVblank(void)
{
    gsm_profile_t *p = GSMProfBuf;
    unsigned int cur;

    if (p == NULL)
        return;
    GSMProfVblanks++;
    cur = ((volatile gsm_profile_t *)UNCACHED_SEG(p))->cur_mode;
    if (cur > 0 && cur <= GSMP_MODE_MAX)
        GSMProfFrames[cur - 1]++;
}

#endif
