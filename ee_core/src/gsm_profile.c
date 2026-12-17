/*
  GSM "Profile": saving the record (the gsmprofile configuration, GSM_PROFILE).

  The recorder (gsm_profile.S) fills the record the launcher reserved at the end of module storage. On IGR
  exit, after the IOP reboot, this copies it to the IOP unchanged and loads gsmprof.irx, which writes it to
  mc0:/RIPTGSM/<game ID>_<tag>_<n>.BIN with the ROM card driver (as the freeze report and IGS use). No formatting
  happens in the game: tools/gsm_profile.py decodes the file on a PC. Then the IOP is rebooted again, so the rest
  of IGR starts from a clean IOP (the same sequence as FreezeDiag_Write).
*/

#include "ee_core.h"
#include "modmgr.h"
#include "iopmgr.h"
#include "modules.h"
#include "util.h"
#include "gsm_api.h"
#include "gsm_profile.h"
#include <iopcontrol.h>

extern gsm_profile_t *GSMProfBuf;
void GSMProfile_Finish(gsm_profile_t *p); // gsm_api.c

void GSMProfile_Write(void)
{
    static const char hex[] = "0123456789ABCDEF";
    gsm_profile_t *p = GSMProfBuf;
    char arg[9]; // the IOP address of the copy, eight hex digits
    u8 *iop;
    int i;

    if (p == NULL)
        return;
    GSMProfBuf = NULL; // once

    // The trap is off (DisableGSM / DisableGSProfiler): the counts, the VBlank timing and GSM's output go in, past the
    // cache, so the copy below reads one consistent record.
    GSMProfile_Finish(p);

    if (EnableDebug)
        DBGCOL(0xFF0080, GSMPROF, "Loading the memory card drivers");
    LoadModule("rom0:SIO2MAN", 0, NULL);
    LoadModule("rom0:MCMAN", 0, NULL);

    iop = SifAllocIopHeap(GSMP_BYTES);
    if (iop != NULL) {
        FlushCache(0); // CopyToIop DMAs from memory, not from the cache
        CopyToIop(p, GSMP_BYTES, iop);
        for (i = 0; i < 8; i++)
            arg[i] = hex[((u32)iop >> (28 - 4 * i)) & 0xF];
        arg[8] = '\0';
        if (EnableDebug)
            DBGCOL(0xFFFF00, GSMPROF, "Writing the profile file");
        LoadOPLModule(OPL_MODULE_ID_GSMPROF, 0, sizeof(arg), arg);
        SifFreeIopHeap(iop);
    }

    if (EnableDebug)
        DBGCOL(0x004080, GSMPROF, "Rebooting the IOP after the save");
    SifExitIopHeap();
    LoadFileExit();
    SifExitRpc();

    SifInitRpc(0);
    while (!Reset_Iop("", 0)) {
        ;
    }
    while (!SifIopSync()) {
        ;
    }
    SifInitRpc(0);
    SifInitIopHeap();
    LoadFileInit();
    sbv_patch_enable_lmb();
}
