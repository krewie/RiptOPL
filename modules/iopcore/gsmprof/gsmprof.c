/*
  GSM "Profile only" record writer (the gsmprofile configuration only).

  ee_core loads this once, after the IGR IOP reboot, with ROM SIO2MAN and MCMAN already loaded. argv[1] is the
  IOP address (eight hex digits) where ee_core copied the 1 KB profile record (ee_core/include/gsm_profile.h).
  It writes the record unchanged to the file the launcher chose at launch (save_slot, save_run:
  mcN:/RIPTGSM/<game ID>_<tag>_<n>.BIN), and does nothing else: one open, one write, one close, as freezediag.irx does.
  Creating the folder and finding a free number happen in the launcher, with its own card stack; done here, with
  the ROM card driver, the IGR exit hung (FFX). tools/gsm_profile.py decodes the files on a PC.
*/

#include "irx_imports.h"
#include "gsm_profile.h"

#define MODNAME "gsmprof"
IRX_ID(MODNAME, 1, 1);

static unsigned int parse_hex8(const char *s)
{
    unsigned int v = 0;
    int i;

    for (i = 0; i < 8; i++) {
        char c = s[i];

        if (c >= '0' && c <= '9')
            v = (v << 4) | (unsigned int)(c - '0');
        else if (c >= 'A' && c <= 'F')
            v = (v << 4) | (unsigned int)(c - 'A' + 10);
        else if (c >= 'a' && c <= 'f')
            v = (v << 4) | (unsigned int)(c - 'a' + 10);
        else
            return 0;
    }
    return v;
}

int _start(int argc, char *argv[])
{
    const gsm_profile_t *p;
    char path[48];
    int fd;

    if (argc < 2 || argv[1] == NULL)
        return MODULE_NO_RESIDENT_END;
    p = (const gsm_profile_t *)parse_hex8(argv[1]);
    if (p == NULL || p->magic != GSMP_MAGIC)
        return MODULE_NO_RESIDENT_END;
    if (p->save_slot < 1 || p->save_slot > 2 || p->save_run < 1 || p->save_run > GSMP_RUNS)
        return MODULE_NO_RESIDENT_END; // the launcher found no card with room for the folder

    gsmp_card_path(path, p->save_slot - 1, p->game_id, p->save_tag, p->save_run);
    fd = open(path, O_WRONLY | O_CREAT | O_TRUNC);
    if (fd < 0)
        return MODULE_NO_RESIDENT_END;
    write(fd, (void *)p, GSMP_BYTES);
    close(fd);
    return MODULE_NO_RESIDENT_END;
}
