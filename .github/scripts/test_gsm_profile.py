"""GSM "Profile only" (the gsmprofile configuration): the record layout and its PC decoder.

ee_core/include/gsm_profile.h defines the 1 KB record that ee_core/src/gsm_profile.S fills and gsmprof.irx saves.
tools/gsm_profile.py reads it on a PC. This checks that the two agree, decodes a synthetic Silent Hill 2 record
(register values from the SH2 480p investigation) and checks the wiring that keeps the feature out of every other
build.
"""
from pathlib import Path
import contextlib
import io
import re
import struct
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
import gsm_profile as gp  # noqa: E402
import build_edition as editions  # noqa: E402

FAILURES = []


def check(cond, what):
    if not cond:
        FAILURES.append(what)


def read(path):
    return (ROOT / path).read_text(encoding="utf-8")


header = read("ee_core/include/gsm_profile.h")
D = {m.group(1): int(m.group(2), 0) for m in re.finditer(r"#define (GSMP_\w+)\s+(0x[0-9A-Fa-f]+|\d+)\b", header)}

# -- layout: the C header and the Python decoder --
check(D["GSMP_MAGIC"] == gp.MAGIC and D["GSMP_VERSION"] == gp.VERSION and D["GSMP_BYTES"] == gp.BYTES, "magic, version, size")
for name, value in (("CRT", gp.CRT), ("MODE", gp.MODE), ("SITE", gp.SITE), ("VALUE", gp.VALUE), ("CSR", gp.CSR)):
    check(D["GSMP_" + name] == value, "table offset " + name)
for name, value in (("CRT", gp.CRT_MAX), ("MODE", gp.MODE_MAX), ("SITE", gp.SITE_MAX), ("VALUE", gp.VALUE_MAX),
                    ("CSR", gp.CSR_MAX)):
    check(D["GSMP_%s_MAX" % name] == value, "table size " + name)
for name, st in (("CRT", gp.CRT_ENTRY), ("MODE", gp.MODE_ENTRY), ("SITE", gp.SITE_ENTRY), ("VALUE", gp.VALUE_ENTRY),
                 ("CSR", gp.CSR_ENTRY)):
    check(D["GSMP_%s_SIZE" % name] == st.size, "entry size " + name)
check(gp.HEADER.size == D["GSMP_CRT"], "the header ends where the SetGsCrt table starts")
check(D["GSMP_CSR"] + gp.CSR_MAX * gp.CSR_ENTRY.size == D["GSMP_OUT"] == gp.OUT, "the output block follows the CSR table")
check(gp.OUT + gp.OUT_BLOCK.size == 0x474 and D["GSMP_O_VB_MAX"] + 4 == 0x474, "output block layout")
check(D["GSMP_O_CRT"] == gp.OUT + 88 and D["GSMP_O_VB_CYCLES"] == gp.OUT + 96, "output block offsets")
check(D["GSMP_H_GSM_APPLIED"] == 0x53 and D["GSMP_H_SAVE_TAG"] == 0x54, "run kind and tag in the header")
check(gp.SIZES[1] == 1024 and gp.SIZES[2] == gp.BYTES, "version 1 files still read")
check(D["GSMP_MODE"] % 16 == 0 and D["GSMP_VALUE"] % 16 == 0 and D["GSMP_MODE_SIZE"] % 8 == 0,
      "64-bit fields are 8-byte aligned for ld/sd in gsm_profile.S")


class Rec:
    """Build a record from the C header's offsets only, independently of the decoder's structs."""

    def __init__(self, game="SLPM_650.98"):
        self.b = bytearray(gp.BYTES)
        self.put("<I", "GSMP_H_MAGIC", gp.MAGIC)
        self.put("<H", "GSMP_H_VERSION", gp.VERSION)
        self.put("<H", "GSMP_H_BYTES", gp.BYTES)
        self.b[D["GSMP_H_GAME_ID"]:D["GSMP_H_GAME_ID"] + len(game)] = game.encode()
        self.b[D["GSMP_H_RIPTOPL"]:D["GSMP_H_RIPTOPL"] + 7] = b"profile"
        self.b[D["GSMP_H_ROMVER"]:D["GSMP_H_ROMVER"] + 14] = b"0220JC20060210"
        self.put("<I", "GSMP_H_GS_CSR", 0x551B0000)
        self.put("<B", "GSMP_H_FLAGS", 0x07)

    def put(self, fmt, where, value, base=0):
        struct.pack_into(fmt, self.b, (D[where] if isinstance(where, str) else where) + base, value)

    def crt(self, i, interlace, mode, ffmd, count, first_vb):
        at = D["GSMP_CRT"] + i * D["GSMP_CRT_SIZE"]
        for f, v in (("GSMP_C_INT", interlace), ("GSMP_C_MODE", mode), ("GSMP_C_FFMD", ffmd), ("GSMP_C_COUNT", count)):
            self.put("<H", D[f], v, at)
        self.put("<I", D["GSMP_C_FIRST_VB"], first_vb, at)

    def mode(self, i, pmode, smode2, d2, writes, frames, first_vb, pc):
        at = D["GSMP_MODE"] + i * D["GSMP_MODE_SIZE"]
        self.put("<Q", D["GSMP_M_DISPLAY2"], d2, at)
        self.put("<H", D["GSMP_M_PMODE"], pmode, at)
        self.put("<B", D["GSMP_M_SMODE2"], smode2, at)
        for f, v in (("GSMP_M_WRITES", writes), ("GSMP_M_FRAMES", frames), ("GSMP_M_FIRST_VB", first_vb), ("GSMP_M_PC", pc)):
            self.put("<I", D[f], v, at)

    def csr(self, i, pc, width, ctx, count):
        at = D["GSMP_CSR"] + i * D["GSMP_CSR_SIZE"]
        self.put("<I", D["GSMP_R_PC"], pc, at)
        self.put("<B", D["GSMP_R_WIDTH"], width, at)
        self.put("<B", D["GSMP_R_CTX"], ctx, at)
        self.put("<I", D["GSMP_R_COUNT"], count, at)

    def site(self, i, pc, reg, ctx, count):
        at = D["GSMP_SITE"] + i * D["GSMP_SITE_SIZE"]
        self.put("<I", D["GSMP_S_PC"], pc, at)
        self.put("<B", D["GSMP_S_REG"], reg, at)
        self.put("<B", D["GSMP_S_CTX"], ctx, at)
        self.put("<I", D["GSMP_S_COUNT"], count, at)


# -- Silent Hill 2: NTSC interlaced FIELD, DISPLAY2 0x0037F9FF0203228C, CSR read by the VBlank handler --
SH2_GAME = 0x0037F9FF0203228C
SH2_BOOT = 0x001FF9FF0203228C
run1 = Rec()
run1.put("<I", "GSMP_H_VBLANKS", 36000)
run1.crt(0, 1, 0x02, 0, 3, 10)
run1.mode(0, 0x66, 0x1, SH2_GAME, 1188, 34000, 400, 0x00123450)
run1.mode(1, 0x66, 0x3, SH2_BOOT, 12, 1600, 20, 0x00123450)
run1.mode(2, 0x66, 0x1, SH2_BOOT, 1, 2, 398, 0x00123450)  # a transition: two frames
run1.csr(0, 0x002AC6AC, 6, gp.CTX_IRQ, 30000)
run1.csr(1, 0x001FB294, 6, gp.CTX_USER, 900)
run1.site(0, 0x00123450, 10, gp.CTX_USER, 1201)
run2 = Rec()
run2.put("<I", "GSMP_H_VBLANKS", 6000)
run2.crt(0, 1, 0x02, 0, 1, 10)
run2.mode(0, 0x66, 0x1, SH2_GAME, 200, 5900, 30, 0x00123450)
run2.csr(0, 0x002AC654, 6, gp.CTX_IRQ, 2810)

with tempfile.TemporaryDirectory() as tmp:
    for n, r in ((1, run1), (2, run2)):
        (Path(tmp) / ("SLPM_650.98_%d.BIN" % n)).write_bytes(bytes(r.b))
    games = gp.load([tmp])
    check(list(games) == ["SLPM_650.98 NAT"], "a game's runs merge into one profile")
    prof = games["SLPM_650.98 NAT"]
    sh2fit = {f[0]: f for f in prof.fit()}
    check(sh2fit["720p"][5] == 448 and sh2fit["720p"][2] == 1 and sh2fit["1080p"][5] == 896,
          "SH2's DH 895 fits as 448 lines: 1x at 720p, 2x (896) at 1080")
    check(len(prof.files) == 2 and prof.vblanks == 42000, "frames add up over runs")
    modes = prof.ranked_modes()
    check(modes[0]["shown"] == SH2_GAME and modes[0]["frames"] == 39900, "the gameplay mode leads, frames merged")
    check(modes[0]["geo"]["DX"] == 652 and modes[0]["geo"]["DY"] == 50 and modes[0]["geo"]["MAGH"] == 4 and
          modes[0]["geo"]["DH"] == 895 and modes[0]["geo"]["width"] == 512, "DISPLAY2 decoded as in the SH2 findings")
    check(len(prof.main_modes()) == 2, "boot mode counted, the two-frame transition left out")
    sug, warn = prof.suggestions()
    keys = {k: (v, why) for k, v, why in sug}
    check(keys.get("$GSMFIELDFix", (None,))[0] == 1 and "interrupt" in keys["$GSMFIELDFix"][1],
          "CSR read from an interrupt handler -> FIELD Flipping with the DXE build")
    check(keys.get("$EnableGSM", (None,))[0] == 1 and "FIELD" in keys["$EnableGSM"][1], "native mode named")
    check(any("DH 447" in w for w in warn), "the SH2/SH3 DH 447 fix is pointed at")
    check(any("2 modes" in w for w in warn), "several modes on screen are warned about")
    report = prof.report()
    check("002AC6AC" in report and "interrupt" in report, "the report lists the CSR read place and its context")
    check("GS rev 0x1B id 0x55" in report and "0220JC20060210" in report, "console identification in the report")
    out = Path(tmp) / "compat.csv"
    with contextlib.redirect_stdout(io.StringIO()):
        rc = gp.main([tmp, "--csv", str(out)])
    check(rc == 0 and "SLPM_650.98" in out.read_text(), "CSV line per game")
    bad = Path(tmp) / "bad.BIN"
    bad.write_bytes(b"\0" * gp.BYTES)
    try:
        gp.load([str(bad)])
        check(False, "a file that is no record is refused")
    except ValueError:
        pass

# -- a progressive game with no CSR reads: no FIELD Flipping --
prog = Rec("SLUS_200.00")
prog.put("<I", "GSMP_H_VBLANKS", 600)
prog.crt(0, 0, 0x50, 1, 1, 0)
prog.mode(0, 0x66, 0x0, 0x001DF9FF0182300C, 50, 600, 0, 0x00100000)
p2 = gp.Profile()
p2.add("x.BIN", bytes(prog.b))
check(("$GSMFIELDFix", 1) not in [(k, v) for k, v, _ in p2.suggestions()[0]], "no CSR reads, progressive: no FIELD fix")

# -- wiring: only the gsmprofile configuration builds any of it --
std = {t["name"]: t for t in editions.definition("riptopl")["targets"]}
prof_cfg = {t["name"]: t for t in editions.definition("riptopl", "gsmprofile")["targets"]}
check("GSM_PROFILE" not in std["eecore"].get("defines", []) and "gsmprof" not in std, "standard build untouched")
check("GSM_PROFILE" in prof_cfg["eecore"]["defines"] and "GSM_PROFILE" in prof_cfg["riptopl"]["defines"], "both sides defined")
check("ee_core/src/gsm_profile.c" in prof_cfg["eecore"]["sources"] and "gsmprof" in prof_cfg["riptopl"]["embed_irx"],
      "writer sources and module embedded")
check("IGR_MENU" not in prof_cfg["eecore"].get("defines", []), "the in-game menu is left out for ram84 room")
engine = read("ee_core/src/gsm_engine.S")
check(re.search(r"#ifdef GSM_PROFILE\n#include \"gsm_profile.S\"\n#endif", engine) is not None, "recorder only in GSM_PROFILE")
for label in ("jal     profile_write", "jal     profile_csr", "jal     profile_setgscrt"):
    i = engine.find(label)
    check(i > 0 and engine.rfind("#ifdef GSM_PROFILE", 0, i) > engine.rfind("#endif", 0, i), label + " is guarded")
mods = read("ee_core/include/modules.h")
check(re.search(r"#ifdef GSM_PROFILE\n(?:\s*//[^\n]*\n)*\s*OPL_MODULE_ID_GSMPROF,\n#endif", mods) is not None, "module ID guarded")
# -- FFX (SLPS_250.88), the first record from hardware: PMODE alternates 0x0066 / 0x8067 over one picture, the kernel's
#    SetGsCrt writes the timing registers, Debug Colors write BGCOLOR from ee_core --
FFX = 0x0019F9FF0204027C
ffx = Rec("SLPS_250.88")
ffx.put("<I", "GSMP_H_VBLANKS", 1469)
ffx.crt(0, 1, 0x02, 0, 2, 0)
ffx.mode(0, 0x8067, 0x1, FFX, 1396, 1103, 366, 0x0011FCD8)
ffx.mode(1, 0x0066, 0x1, FFX, 4, 366, 0, 0x002D9A50)
ffx.mode(2, 0x0066, 0x1, FFX, 1395, 0, 366, 0x002D9A20)
ffx.mode(3, 0x0066, 0x1, 0, 2, 0, 0, 0x002D9A20)
ffx.mode(4, 0x0000, 0x3, 0, 2, 337, 0, 0x8000C1DC)  # SH2-like: frames before the first mode, DISPLAY 0
ffx.csr(0, 0x002D3AE4, 6, gp.CTX_USER, 1402)
for i, (pc, reg) in enumerate(((0x8000C18C, 4), (0x8000C1A0, 5), (0x8000C1D0, 6), (0x8000C200, 3))):
    ffx.site(i, pc, reg, gp.CTX_KERNEL, 4)
    at = D["GSMP_VALUE"] + i * D["GSMP_VALUE_SIZE"]
    ffx.put("<Q", D["GSMP_V_VALUE"], 0x1234 + i, at)
    ffx.put("<B", D["GSMP_V_REG"], reg, at)
    ffx.put("<I", D["GSMP_V_COUNT"], 4, at)
ffx.site(4, 0x00088690, 14, gp.CTX_USER, 7)
with tempfile.TemporaryDirectory() as tmp:
    (Path(tmp) / "SLPS_250.88_1.BIN").write_bytes(bytes(ffx.b))
    (Path(tmp) / "SLPS_250.88_2.BIN").write_bytes(b"")  # created at launch, never filled: skipped
    prof = gp.load([tmp])["SLPS_250.88 NAT"]
    modes = prof.ranked_modes()
    check(len(modes) == 1 and modes[0]["frames"] == 1469 and modes[0]["pmodes"] == [0x0066, 0x8067],
          "PMODE's blending bits do not split one picture; the zero DISPLAY is left out")
    fit = {f[0]: f for f in prof.fit()}
    check(fit["720p"][1:3] == (2, 1) and fit["1080p"][1:3] == (3, 2) and fit["480p"][5] == 416,
          "output fit: 512x416 is 2x1 at 720p, 3x2 at 1080")
    check(prof.blank_frames() == 337 and "no picture yet" in prof.report(), "frames with no picture are counted apart")
    sug, warn = prof.suggestions()
    check(not any("timing" in w for w in warn), "the kernel's SetGsCrt timing writes are not the game's")
    check(not any("modes on screen" in w for w in warn), "one picture, no multi-mode warning")
    check(any("Debug Colors" in w for w in warn), "ee_core's BGCOLOR writes are named")
    check("RiptOPL" in prof.report() and "00088690 BGCOLOR  RiptOPL" in prof.report(), "ee_core addresses are RiptOPL's")
    ffx.put("<I", D["GSMP_V_COUNT"], 6, D["GSMP_VALUE"])  # more SYNCH1 writes than the kernel's places counted ...
    (Path(tmp) / "SLPS_250.88_1.BIN").write_bytes(bytes(ffx.b))
    sug, warn = gp.load([tmp])["SLPS_250.88 NAT"].suggestions()
    check(not any("timing" in w for w in warn), "... is no warning: GSM's own SetGsCrt makes the kernel write more")
    ffx.site(5, 0x00123450, 4, gp.CTX_USER, 2)  # a game place writing SYNCH1
    (Path(tmp) / "SLPS_250.88_1.BIN").write_bytes(bytes(ffx.b))
    sug, warn = gp.load([tmp])["SLPS_250.88 NAT"].suggestions()
    check(any("timing (SYNCH1)" in w for w in warn), "timing written from the game's code is the game's")
    ffx.site(5, 0, 0, 0, 0)

# -- a GSM run (version 2): FFX at 480p, GSM's output kept, VBlanks timed --
gsm = Rec("SLPS_250.88")
gsm.put("<I", "GSMP_H_VBLANKS", 1800)
gsm.put("<B", "GSMP_H_GSM_APPLIED", 1)
gsm.b[D["GSMP_H_SAVE_TAG"]:D["GSMP_H_SAVE_TAG"] + 4] = b"480P"
gsm.put("<B", "GSMP_H_GSM_FIELDFIX", 0)
gsm.mode(0, 0x8067, 0x1, FFX, 3600, 1800, 0, 0x0011FCD8)
gsm.csr(0, 0x002D3AE4, 6, gp.CTX_USER, 1700)
out_display = 0x001DF59F0101D2E0  # some 480p DISPLAY2
struct.pack_into("<Q", gsm.b, D["GSMP_O_REGS"] + 8 * 10, out_display)
struct.pack_into("<3h", gsm.b, D["GSMP_O_CRT"], 0, 0x50, 1)
frame = round(gp.EE_HZ / 59.94)
struct.pack_into("<QIII", gsm.b, D["GSMP_O_VB_CYCLES"], frame * 1799, 1799, frame - 50, frame * 3)
with tempfile.TemporaryDirectory() as tmp:
    (Path(tmp) / "SLPS_250.88_480P_1.BIN").write_bytes(bytes(gsm.b))
    (Path(tmp) / "SLPS_250.88_NAT_1.BIN").write_bytes(bytes(ffx.b))
    games = gp.load([tmp])
    check(sorted(games) == ["SLPS_250.88 480P", "SLPS_250.88 NAT"], "native and GSM runs are reported apart")
    prof = games["SLPS_250.88 480P"]
    check(prof.applied and prof.out["mode"] == 0x50 and prof.out["regs"]["DISPLAY2"] == out_display, "GSM's output read")
    check(abs(prof.measured_hz() - 59.94) < 0.01, "VBlank rate measured")
    text = prof.report()
    check("as expected (59.94)" in text and "GSM output" in text and "480p" in text, "output section and rate check")
    check("FIELD Flipping is off" in text and "Suggested settings" not in text, "a GSM run gets checks, not suggestions")
    struct.pack_into("<Q", gsm.b, D["GSMP_O_VB_CYCLES"], round(gp.EE_HZ / 50.0) * 1799)
    (Path(tmp) / "SLPS_250.88_480P_1.BIN").write_bytes(bytes(gsm.b))
    check("not running the timing" in gp.load([tmp])["SLPS_250.88 480P"].report(), "a wrong rate is flagged")
    v1 = bytearray(ffx.b[:1024])
    struct.pack_into("<HH", v1, 4, 1, 1024)
    (Path(tmp) / "SLPS_250.88_1.BIN").write_bytes(bytes(v1))
    check(len(gp.load([tmp])["SLPS_250.88 NAT"].files) == 2, "a version 1 file joins the native runs")

check("beq     $t5, $t6, pw_site_done" in read("ee_core/src/gsm_profile.S"), "BGCOLOR (Debug Colors) takes no write place")
irx = read("modules/iopcore/gsmprof/gsmprof.c")
check("O_WRONLY | O_CREAT | O_TRUNC" in irx and "gsmp_card_path" in irx, "writer path and flags")
check("mkdir" not in irx and "O_RDONLY" not in irx, "the IGR writer only opens and writes (the launcher picks the file)")
check("mc0:/RIPTGSM/" in read("ee_core/include/gsm_profile.h"), "card folder")
check("GSMProfilePickCard" in read("src/core/gsm.cpp"), "the launcher picks the card file")
check(len("mc0:/RIPTGSM/") + 15 + len("_9.BIN") - len("mc0:/") <= 31 + len("RIPTGSM/"), "card names stay short")

if FAILURES:
    for f in FAILURES:
        print("FAIL: " + f)
    sys.exit(1)
print("test_gsm_profile: all checks passed")
