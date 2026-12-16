/*
  GSM "Profile only" record writer (the gsmprofile configuration only).

  ee_core loads this once, after the IGR IOP reboot, with ROM SIO2MAN and MCMAN already loaded. argv[1] is the
  IOP address (eight hex digits) where ee_core copied the 1 KB profile record (ee_core/include/gsm_profile.h).
  It is written unchanged to mc0:/RIPTGSM/<game ID>_<n>.BIN (mc1 if slot 1 has no card), n the first free number
  from 1 to 9; with all nine taken, _9 is written again. Every run of a game thereby keeps its own file, since
  nothing switches profiling off by itself. tools/gsm_profile.py decodes the files on a PC.
*/

#include "irx_imports.h"
#include "gsm_profile.h"

#define MODNAME "gsmprof"
IRX_ID(MODNAME, 1, 1);

#define GSMP_RUNS 9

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

// "mcN:/RIPTGSM/" + the game ID (letters, digits, '_' and '.' only; anything else becomes '_') + "_n.BIN"
static int make_path(char *path, int slot, const char *id, int run)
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
        const char *none = "UNKNOWN";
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

static int save(int slot, const gsm_profile_t *p)
{
    char path[48];
    int run, fd, written;

    make_path(path, slot, p->game_id, 1);
    path[12] = '\0'; // "mcN:/RIPTGSM"
    mkdir(path);     // fails harmlessly when it is there already

    for (run = 1; run < GSMP_RUNS; run++) {
        make_path(path, slot, p->game_id, run);
        fd = open(path, O_RDONLY);
        if (fd < 0)
            break;
        close(fd);
    }
    make_path(path, slot, p->game_id, run);

    fd = open(path, O_WRONLY | O_CREAT | O_TRUNC);
    if (fd < 0)
        return 0;
    written = write(fd, (void *)p, GSMP_BYTES);
    close(fd);
    return written == GSMP_BYTES; // no card in this slot: the open above failed
}

int _start(int argc, char *argv[])
{
    const gsm_profile_t *p;

    if (argc < 2 || argv[1] == NULL)
        return MODULE_NO_RESIDENT_END;
    p = (const gsm_profile_t *)parse_hex8(argv[1]);
    if (p == NULL || p->magic != GSMP_MAGIC)
        return MODULE_NO_RESIDENT_END;

    if (!save(0, p))
        save(1, p);
    return MODULE_NO_RESIDENT_END;
}
