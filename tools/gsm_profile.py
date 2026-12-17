#!/usr/bin/env python3
"""Decode GSM "Profile" records: suggest GSM settings, and check GSM's output (the gsmprofile configuration).

A game launched with "Profile" on records what it asks of the GS (ee_core/src/gsm_profile.S); IGR exit saves the
record to mc0:/RIPTGSM/<game ID>_<tag>_<n>.BIN. With Enable GSM off the game runs at its own mode (tag NAT, a native
run: this script suggests settings); with it on, GSM applies the game's settings and the record also keeps what GSM
sent and the VBlank rate the console really produced (tag: the output mode, 480P, 720P, ...: this script checks it).
Runs are merged per game and kind. Copy the folder to a PC and run:

    python3 tools/gsm_profile.py RIPTGSM/              # a report per game, every run of a game merged
    python3 tools/gsm_profile.py RIPTGSM/ --csv compat.csv
    python3 tools/gsm_profile.py SLPM_650.98_1.BIN --runs   # each file on its own, not merged

The layout is ee_core/include/gsm_profile.h (version 2; version 1 files, from before the tags, still read); .github/scripts/test_gsm_profile.py checks that this
file and that header agree. Standard library only.
"""
import argparse
import csv
import os
import struct
import sys

MAGIC = 0x504D5347
VERSION = 2
BYTES = 1280
SIZES = {1: 1024, 2: 1280}
EE_HZ = 294912000

CRT_MAX, MODE_MAX, SITE_MAX, VALUE_MAX, CSR_MAX = 4, 8, 16, 10, 6
CRT, MODE, SITE, VALUE, CSR = 0x080, 0x0C0, 0x240, 0x300, 0x3A0

HEADER = struct.Struct("<IHH16s24s16sIIBBBBhhBBBB6s6xIIIIHBB12x")
OUT = 0x400
OUT_BLOCK = struct.Struct("<11Q3h2xQIII")
CRT_ENTRY = struct.Struct("<HHHHII")
MODE_ENTRY = struct.Struct("<QQHBxIIIIIII")
SITE_ENTRY = struct.Struct("<IBBHI")
VALUE_ENTRY = struct.Struct("<QB3xI")
CSR_ENTRY = struct.Struct("<IBBHII")

OVF = {0x01: "SetGsCrt", 0x02: "display modes", 0x04: "write places", 0x08: "register values", 0x10: "CSR reads"}
F_RECORDING, F_VBLANK, F_SAVED = 0x01, 0x02, 0x04
CTX_IRQ, CTX_KERNEL, CTX_USER = 0x01, 0x02, 0x04

REGS = ["PMODE", "SMODE1", "SMODE2", "SRFSH", "SYNCH1", "SYNCH2", "SYNCV", "DISPFB1",
        "DISPLAY1", "DISPFB2", "DISPLAY2", "EXTBUF", "EXTDATA", "EXTWRITE", "BGCOLOR", "REG_F0",
        "CSR", "IMR", "REG_1020", "REG_1030", "BUSDIR", "REG_1050", "REG_1060", "REG_1070",
        "SIGLBLID", "REG_1090", "REG_10A0", "REG_10B0", "REG_10C0", "REG_10D0", "REG_10E0", "REG_10F0"]
LOADS = ["lb (8, signed)", "lbu (8)", "lh (16, signed)", "lhu (16)", "lw (32)", "lwu (32)", "ld (64)", "lq (128)"]
GS_MODES = {0x02: "NTSC", 0x03: "PAL", 0x50: "480p", 0x51: "1080i", 0x52: "720p", 0x53: "576p", 0x54: "1080p",
            0x1A: "VGA 640x480 60", 0x1B: "VGA 640x480 72", 0x1C: "VGA 640x480 75", 0x1D: "VGA 640x480 85",
            0x2A: "VGA 800x600 56", 0x2B: "VGA 800x600 60", 0x2C: "VGA 800x600 72", 0x2D: "VGA 800x600 75",
            0x2E: "VGA 800x600 85", 0x3B: "VGA 1024x768 60", 0x3C: "VGA 1024x768 70", 0x3D: "VGA 1024x768 75",
            0x3E: "VGA 1024x768 85", 0x4A: "VGA 1280x1024 60", 0x4B: "VGA 1280x1024 75"}
# VBlanks per second each output mode should give (interlaced modes: one per field). GSM's own 1080p (0x54) has no
# known rate yet: the measurement is what tells.
MODE_HZ = {0x02: 59.94, 0x03: 50.0, 0x50: 59.94, 0x51: 59.94, 0x52: 59.94, 0x53: 50.0}
MODE_HZ.update({m: float(GS_MODES[m].split()[-1]) for m in GS_MODES if GS_MODES[m].startswith("VGA")})
OUT_REGS = ["PMODE", "SMODE1", "SMODE2", "SRFSH", "SYNCH1", "SYNCH2", "SYNCV", "DISPFB1", "DISPLAY1", "DISPFB2", "DISPLAY2"]
PSM = {0x00: "PSMCT32", 0x01: "PSMCT24", 0x02: "PSMCT16", 0x0A: "PSMCT16S"}
# $GSMVMode rows (src/ui/guigame.cpp gsmvmodeNames) the suggestions use
VMODE_480P = 8


def ctx_text(ctx):
    names = [n for bit, n in ((CTX_IRQ, "interrupt"), (CTX_KERNEL, "kernel"), (CTX_USER, "game")) if ctx & bit]
    return "+".join(names) or "?"


def owner(pc):
    """Whose code made the access, by address: the BIOS kernel (0x80000000 up), RiptOPL's ee_core (it lives in
    0x80000-0xFFFFF, below every game) or the game (0x100000 up, its ELF and the modules it loads)."""
    if pc >= 0x80000000:
        return "kernel"
    if 0x80000 <= pc < 0x100000:
        return "RiptOPL"
    return "game"


def status_text(status):
    """COP0 Status bits 0-15 as the trap saw them (0 in records from before they were kept)."""
    if not status:
        return ""
    return "  [Status %04X: EXL %d ERL %d KSU %d IE %d%s]" % (
        status, status >> 1 & 1, status >> 2 & 1, status >> 3 & 3, status & 1,
        ", interrupts off" if not status & 1 else "")


def where(pc, ctx):
    o = owner(pc)
    return o if o != "game" else ("game, interrupt" if ctx & CTX_IRQ else "game")


def cstr(raw):
    return raw.split(b"\0", 1)[0].decode("ascii", "replace")


def display(value):
    dx, dy = value & 0xFFF, (value >> 12) & 0x7FF
    magh, magv = (value >> 23) & 0xF, (value >> 27) & 0x3
    dw, dh = (value >> 32) & 0xFFF, (value >> 44) & 0x7FF
    return {"DX": dx, "DY": dy, "MAGH": magh, "MAGV": magv, "DW": dw, "DH": dh,
            "width": (dw + 1) // (magh + 1), "lines": (dh + 1) // (magv + 1)}


def dispfb(value):
    return "FBW %d (%d px) PSM %s DBX %d DBY %d" % ((value >> 9) & 0x3F, ((value >> 9) & 0x3F) * 64,
                                                   PSM.get((value >> 15) & 0x1F, hex((value >> 15) & 0x1F)),
                                                   (value >> 32) & 0x7FF, (value >> 43) & 0x7FF)


class Profile:
    """One game: a single record, or several runs merged (distinct values joined, counts added)."""

    def __init__(self):
        self.files, self.game, self.header = [], "", {}
        self.kind, self.applied, self.out = "NAT", False, None
        self.vblanks = self.gs_writes = self.csr_reads = self.other = 0
        self.vb_cycles = self.vb_timed = self.vb_max = 0
        self.vb_min = None
        self.overflow = self.flags = 0
        self.crt, self.modes, self.sites, self.values, self.csr = {}, {}, {}, {}, {}

    def add(self, path, data):
        if len(data) < HEADER.size:
            raise ValueError("%s: %d bytes, too short for a record" % (path, len(data)))
        h = HEADER.unpack_from(data, 0)
        (magic, version, size, game, riptopl, romver, gs_csr, compat, en, vmode, hs, vs, xo, yo, ff, _slot, _run,
         applied, tag, vblanks, gs_writes, csr_reads, other, overflow, cur_mode, flags) = h
        if magic != MAGIC:
            raise ValueError("%s: not a GSM profile record" % path)
        if SIZES.get(version) != size or len(data) < size:
            raise ValueError("%s: record version %d (%d bytes), this script reads versions %s" % (
                path, version, size, ", ".join(map(str, sorted(SIZES)))))
        self.kind = cstr(tag) if version >= 2 and cstr(tag) else "NAT"
        self.applied = version >= 2 and bool(applied)
        if version >= 2:
            regs = OUT_BLOCK.unpack_from(data, OUT)
            out_regs, (o_int, o_mode, o_ffmd), (cyc, timed, vmin, vmax) = regs[:11], regs[11:14], regs[14:]
            if self.applied:
                self.out = {"regs": dict(zip(OUT_REGS, out_regs)), "interlace": o_int, "mode": o_mode, "ffmd": o_ffmd}
            self.vb_cycles += cyc
            self.vb_timed += timed
            if vmin:
                self.vb_min = vmin if self.vb_min is None else min(self.vb_min, vmin)
            self.vb_max = max(self.vb_max, vmax)
        self.files.append(path)
        self.game = self.game or cstr(game)
        self.header = {"riptopl": cstr(riptopl), "romver": cstr(romver), "gs_rev": (gs_csr >> 16) & 0xFF,
                       "gs_id": (gs_csr >> 24) & 0xFF, "compat": compat,
                       "gsm": {"enabled": en, "vmode": vmode, "hscale": hs, "vscale": vs, "xoff": xo, "yoff": yo,
                               "fieldfix": ff}}
        base_vb = self.vblanks  # runs are laid end to end, so first-seen times keep their order
        self.vblanks += vblanks
        self.gs_writes += gs_writes
        self.csr_reads += csr_reads
        self.other += other
        self.overflow |= overflow
        self.flags |= flags
        for i in range(CRT_MAX):
            interlace, mode, ffmd, count, first, first_vb = CRT_ENTRY.unpack_from(data, CRT + 16 * i)
            if count:
                e = self.crt.setdefault((interlace, mode, ffmd), {"count": 0, "first_vb": base_vb + first_vb})
                e["count"] += count
        for i in range(MODE_MAX):
            d1, d2, pmode, smode2, writes, frames, first, last, first_vb, pc, _ = MODE_ENTRY.unpack_from(data, MODE + 48 * i)
            if writes:
                e = self.modes.setdefault((pmode, smode2, d1, d2), {"writes": 0, "frames": 0, "first_vb": base_vb + first_vb,
                                                                     "pc": pc})
                e["writes"] += writes
                e["frames"] += frames
        for i in range(SITE_MAX):
            pc, reg, ctx, status, count = SITE_ENTRY.unpack_from(data, SITE + 12 * i)
            if pc:
                e = self.sites.setdefault((pc, reg), {"count": 0, "ctx": 0, "status": status})
                e["count"] += count
                e["ctx"] |= ctx
        for i in range(VALUE_MAX):
            value, reg, count = VALUE_ENTRY.unpack_from(data, VALUE + 16 * i)
            if count:
                self.values[(reg, value)] = self.values.get((reg, value), 0) + count
        for i in range(CSR_MAX):
            pc, width, ctx, status, count, first_vb = CSR_ENTRY.unpack_from(data, CSR + 16 * i)
            if pc:
                e = self.csr.setdefault((pc, width), {"count": 0, "ctx": 0, "first_vb": base_vb + first_vb,
                                                      "status": status})
                e["count"] += count
                e["ctx"] |= ctx

    # -- reading it --
    def measured_hz(self):
        return EE_HZ * self.vb_timed / self.vb_cycles if self.vb_cycles else None

    def ntsc(self):
        return not any(mode == 0x03 for _, mode, _ in self.crt)

    def seconds(self, vblanks):
        return vblanks / (59.94 if self.ntsc() else 50.0)

    def ranked_modes(self):
        """Pictures by frames shown, most first; each with its decoded geometry. The recorder keeps every distinct
        (PMODE, SMODE2, DISPLAY1, DISPLAY2); here those that put the same picture on the TV are one: PMODE's blending
        bits (ALP, MMOD, ...) change from frame to frame in many games (FFX: 0x0066 and 0x8067) and GSM ignores them.
        The all-zero DISPLAY the kernel and games write while they set up is no picture: left out here, its frames are
        counted by blank_frames() (SH2: its first 5.6 s, before the game's first SetGsCrt)."""
        merged = {}
        for (pmode, smode2, d1, d2), e in self.modes.items():
            circuit = 2 if pmode & 2 else 1  # DISPLAY2 is what reaches the TV when circuit 2 is on
            shown = d2 if circuit == 2 else d1
            if shown == 0:
                continue
            m = merged.get((smode2, circuit, shown))
            if m is None:
                m = merged[(smode2, circuit, shown)] = dict(e, pmodes=[], smode2=smode2, circuit=circuit, shown=shown)
                m["writes"] = m["frames"] = 0
            m["pmodes"].append(pmode)
            m["writes"] += e["writes"]
            m["frames"] += e["frames"]
            if e["first_vb"] < m["first_vb"]:
                m["first_vb"], m["pc"] = e["first_vb"], e["pc"]
        out = []
        for m in merged.values():
            geo = display(m["shown"])
            # (DH+1)/(MAGV+1) as the game wrote it. Not normalised: games differ in how they count interlaced lines
            # (SH2 writes DH 895 for its 448-line picture, the BIOS modes DH 447), and GSM adapts both.
            out.append(dict(m, pmodes=sorted(m["pmodes"]), geo=geo, interlaced=bool(m["smode2"] & 1),
                            frame=bool(m["smode2"] & 2), height=geo["lines"]))
        out.sort(key=lambda m: (-m["frames"], -m["writes"]))
        return out

    def blank_frames(self):
        return sum(e["frames"] for (pmode, _, d1, d2), e in self.modes.items() if (d2 if pmode & 2 else d1) == 0)

    def main_modes(self):
        """The modes that were really on screen: at least half a second and 1% of the frames. The rest are the
        in-between states a game passes through while it writes the registers one at a time."""
        modes = self.ranked_modes()
        total = sum(m["frames"] for m in modes)
        if not total:
            return modes[:1]
        return [m for m in modes if m["frames"] >= max(30, total // 100)] or modes[:1]

    def suggestions(self):
        """(setting, value, reason) and warnings, from the rules in docs/GSM-PROFILE.md."""
        sug, warn = [], []
        modes = self.main_modes()
        main = modes[0] if modes else None
        game_csr = {k: v for k, v in self.csr.items() if owner(k[0]) == "game"}
        byte_reads = [k for k in game_csr if k[1] in (0, 1)]
        interlaced = main["interlaced"] if main else any(i for i, _, _ in self.crt)

        if main:
            sug.append(("$EnableGSM", 1, "native %s %s, %d wide, DH+1 %d" % ("NTSC" if self.ntsc() else "PAL",
                                                                  ("interlaced FRAME" if main["frame"] else "interlaced FIELD")
                                                                  if main["interlaced"] else "progressive",
                                                                  main["geo"]["width"], main["height"])))
            sug.append(("$GSMVMode", VMODE_480P, "480p, the usual target for an NTSC game" if self.ntsc() else
                        "480p; a PAL game may prefer 576p (row 9)"))
            if main["height"] in (448, 896) and main["interlaced"]:
                warn.append("448 lines in a 480-line target: the SH2/SH3 DH 447 fix centres it (V scale or Y offset)")
        if interlaced and game_csr:
            irq = any(v["ctx"] & CTX_IRQ for v in game_csr.values())
            sug.append(("$GSMFIELDFix", 1, "the game reads CSR (%d place%s)%s" % (
                len(game_csr), "" if len(game_csr) == 1 else "s",
                ", from an interrupt handler: needs the DXE build (gsm-dev)" if irq else "")))
        elif interlaced:
            sug.append(("$GSMFIELDFix", 0, "no CSR reads by the game"))
        if byte_reads:
            warn.append("byte reads of CSR at %s: FIELD Flipping cannot change those, a patch is needed" %
                        ", ".join("%08X" % pc for pc, _ in byte_reads))
        # Timing registers the GAME wrote, by the write places: the kernel's SetGsCrt writes them on every call (also the
        # one GSM makes in the game's place), and those are not the game's.
        timing = ("SYNCH1", "SYNCH2", "SYNCV", "SRFSH", "SMODE1")
        raster = sorted({REGS[reg & 31] for (pc, reg) in self.sites if REGS[reg & 31] in timing and owner(pc) == "game"})
        if raster:
            warn.append("the game programs its own timing (%s): GSM may fight it" % ", ".join(raster))
        elif self.overflow & 0x04 and any(REGS[reg] in timing for reg, _ in self.values):
            warn.append("the write places table is full: whether the game writes timing registers itself is unknown")
        if len(modes) > 1:
            warn.append("%d modes on screen (%s): one GSM setting must cover them all" % (
                len(modes), ", ".join("%d wide, DH+1 %d, SMODE2 0x%X" % (m["geo"]["width"], m["height"], m["smode2"])
                                      for m in modes)))
        if any(owner(pc) == "RiptOPL" and REGS[reg & 31] == "BGCOLOR" for pc, reg in self.sites):
            warn.append("Debug Colors were on: their BGCOLOR writes take places in the tables (they are RiptOPL's, not the game's)")
        if self.overflow:
            warn.append("tables full: %s (more values than listed)" % ", ".join(n for b, n in OVF.items() if self.overflow & b))
        if not self.flags & F_VBLANK:
            warn.append("no frame counts: IGR's VBlank handler never ran (the game never opened the pad?)")
        return sug, warn

    # Output modes GSM offers and the room each gives: width in VCK (the GS's video clock, which MAGH repeats each
    # pixel for), height in lines. GSM scales by whole numbers only (H-Mag / V-Mag), so a 512-pixel picture is 1024 VCK at
    # 2x: 2x fits 480p (1440) and 720p (1280), 3x only 1080 (1920).
    TARGETS = (("480p", 1440, 480), ("720p", 1280, 720), ("1080i", 1920, 1080), ("1080p", 1920, 1080))

    def fit(self):
        """For the main picture, the whole-number scales GSM can use at each output, and what is lost or left over.
        Geometry only: whether a game and console run a mode at all is a hardware test."""
        modes = self.main_modes()
        if not modes or not modes[0]["geo"]["width"]:
            return []
        m = modes[0]
        width = m["geo"]["width"]
        lines = m["height"]
        if m["interlaced"] and lines > (512 if self.ntsc() else 600):
            lines //= 2  # SH2's way of counting (DH 895 for 448): what GSM's DH 447 fix shows
        out = []
        for name, vck, tv_lines in self.TARGETS:
            h = max(1, vck // width)
            v = max(1, tv_lines // lines)
            crop = lines * (v + 1) - tv_lines  # what one step taller would cut
            out.append((name, h, v, width * h, vck, lines * v, tv_lines, crop))
        return out

    def expected_hz(self):
        if self.out:
            return MODE_HZ.get(self.out["mode"])
        return 50.0 if not self.ntsc() else 59.94

    def rate_lines(self):
        hz = self.measured_hz()
        if hz is None:
            return ["VBlank rate: not measured (no regular VBlanks timed)"]
        line = "VBlank rate: %.2f Hz measured over %d intervals (shortest %.1f ms, longest %.1f ms)" % (
            hz, self.vb_timed, 1000.0 * (self.vb_min or 0) / EE_HZ, 1000.0 * self.vb_max / EE_HZ)
        want = self.expected_hz()
        if want is None:
            return [line, "  (no expected rate known for this output mode)"]
        if abs(hz - want) <= 1.0:
            return [line + ": as expected (%.2f)" % want]
        return [line, "  ! expected %.2f Hz for %s: the GS is not running the timing it was given" % (
            want, GS_MODES.get(self.out["mode"], "this mode") if self.out else ("NTSC" if self.ntsc() else "PAL"))]

    def output_lines(self):
        o, regs = self.out, self.out["regs"]
        out = ["", "GSM output (what GSM set the GS to send):"]
        out.append("  SetGsCrt in the game's place: interlace=%d mode=0x%02X (%s) ffmd=%d" % (
            o["interlace"], o["mode"] & 0xFFFF, GS_MODES.get(o["mode"], "?"), o["ffmd"]))
        # Which read circuits the game turns on (its PMODE EN1, EN2): GSM's DISPLAY of an unused circuit stays its
        # template, never adapted, and is not on screen
        pmodes = [p for m in self.main_modes() for p in m["pmodes"]]
        used = {1: any(p & 1 for p in pmodes), 2: any(p & 2 for p in pmodes)} if pmodes else {1: True, 2: True}
        for circuit, name in ((1, "DISPLAY1"), (2, "DISPLAY2")):
            if regs[name]:
                g = display(regs[name])
                out.append("  %s 0x%016X: DX %d DY %d MAGH %d MAGV %d DW %d DH %d (%s)" % (
                    name, regs[name], g["DX"], g["DY"], g["MAGH"], g["MAGV"], g["DW"], g["DH"],
                    "%d VCK x %d lines on screen" % (g["DW"] + 1, g["DH"] + 1) if used[circuit] else
                    "circuit %d is off in the game's PMODE: GSM's template, not on screen" % circuit))
        for name in ("SMODE2", "SYNCV", "SMODE1", "SYNCH1", "SYNCH2", "SRFSH", "PMODE"):
            if regs[name]:
                out.append("  %-8s 0x%016X" % (name, regs[name]))
        return out

    def report(self):
        h, out = self.header, []
        out.append("== %s  [%s]  (%d run%s: %s)" % (
            self.game, "native run" if not self.applied else "GSM on, " + self.kind, len(self.files),
            "" if len(self.files) == 1 else "s", ", ".join(os.path.basename(f) for f in self.files)))
        out.append("RiptOPL %s, ROM %s, GS rev 0x%02X id 0x%02X, compat 0x%X" % (
            h["riptopl"], h["romver"] or "?", h["gs_rev"], h["gs_id"], h["compat"]))
        g = h["gsm"]
        out.append("GSM settings %s: %s, mode row %d, H/V scale %d/%d, X/Y %d/%d, FIELD fix %d" % (
            "applied" if self.applied else "stored for the game (not applied)", "on" if g["enabled"] else "off",
            g["vmode"], g["hscale"], g["vscale"], g["xoff"], g["yoff"], g["fieldfix"]))
        out.append("Recorded: %d frames (%.0f s), %d GS writes, %d CSR reads, %d other privileged writes" % (
            self.vblanks, self.seconds(self.vblanks), self.gs_writes, self.csr_reads, self.other))
        out.extend(self.rate_lines())
        if self.out:
            out.extend(self.output_lines())
        out.append("")
        out.append("SetGsCrt calls (the game's own):")
        for (interlace, mode, ffmd), e in sorted(self.crt.items(), key=lambda kv: kv[1]["first_vb"]):
            out.append("  interlace=%d mode=0x%02X (%s) ffmd=%d (%s)  x%d, first at %.1f s" % (
                interlace, mode, GS_MODES.get(mode, "?"), ffmd, "FRAME" if ffmd else "FIELD", e["count"],
                self.seconds(e["first_vb"])))
        out.append("")
        out.append("Display modes (by time on screen):")
        ranked = self.ranked_modes()
        total = sum(m["frames"] for m in ranked) or 1
        main = [(m["smode2"], m["circuit"], m["shown"]) for m in self.main_modes()]
        out.append("  (* the main mode, + also on screen; height is DH+1 as the game wrote it)")
        if self.blank_frames():
            out.append("    no picture yet (DISPLAY 0, before the game set its mode): %d frames" % self.blank_frames())
        for m in ranked:
            geo = m["geo"]
            key = (m["smode2"], m["circuit"], m["shown"])
            out.append("  %s %dx%d %s  %5.1f%%  %d frames, %d writes, first at %.1f s by %08X" % (
                "*" if main and key == main[0] else ("+" if key in main else " "), geo["width"], m["height"],
                ("FRAME" if m["frame"] else "FIELD") if m["interlaced"] else "progressive",
                100.0 * m["frames"] / total, m["frames"], m["writes"], self.seconds(m["first_vb"]), m["pc"]))
            out.append("      SMODE2 0x%X PMODE %s circuit %d DISPLAY%d 0x%016X: DX %d DY %d MAGH %d MAGV %d DW %d DH %d" % (
                m["smode2"], "/".join("0x%04X" % p for p in m["pmodes"]), m["circuit"], m["circuit"], m["shown"],
                geo["DX"], geo["DY"], geo["MAGH"], geo["MAGV"], geo["DW"], geo["DH"]))
        if self.values:
            out.append("")
            out.append("Other registers:")
            for (reg, value), count in sorted(self.values.items()):
                name = REGS[reg]
                text = dispfb(value) if name.startswith("DISPFB") else "0x%016X" % value
                out.append("  %-8s %s  x%d" % (name, text, count))
        out.append("")
        out.append("CSR reads:")
        if not self.csr:
            out.append("  none")
        for (pc, width), e in sorted(self.csr.items(), key=lambda kv: -kv[1]["count"]):
            out.append("  %08X %-16s %-16s x%d, first at %.1f s%s" % (pc, LOADS[width & 7], where(pc, e["ctx"]), e["count"],
                                                                     self.seconds(e["first_vb"]), status_text(e["status"])))
        out.append("")
        out.append("GS write places:")
        for (pc, reg), e in sorted(self.sites.items(), key=lambda kv: -kv[1]["count"]):
            out.append("  %08X %-8s %-16s x%d" % (pc, REGS[reg & 31], where(pc, e["ctx"]), e["count"]))
        fits = self.fit()
        if fits:
            out.append("")
            out.append("Output fit for the main picture (geometry only; whether a mode runs is a hardware test):")
            for name, h, v, w, vck, l, tv, crop in fits:
                out.append("  %-6s H %dx V %dx: %4d of %4d wide (%3.0f%%), %4d of %4d lines (%3.0f%%)%s" % (
                    name, h, v, w, vck, 100.0 * w / vck, l, tv, 100.0 * l / tv,
                    "; %dx tall would cut %d lines" % (v + 1, crop) if crop > 0 else ""))
        sug, warn = self.suggestions()
        out.append("")
        if self.applied:
            # A GSM run: the settings are already chosen; the native run's suggestions do not apply, its checks do
            out.append("Checks for this GSM run:")
            if any(k == "$GSMFIELDFix" and v == 1 for k, v, _ in sug) and not self.header["gsm"]["fieldfix"]:
                warn.insert(0, "the game reads CSR, but FIELD Flipping is off for it: FMVs and field-paced scenes may stall")
            if not warn:
                out.append("  nothing found")
        else:
            out.append("Suggested settings:")
            for key, value, why in sug:
                out.append("  %s=%s   (%s)" % (key, value, why))
        for w in warn:
            out.append("  ! " + w)
        return "\n".join(out)


def load(paths, merge=True):
    files = []
    for p in paths:
        if os.path.isdir(p):
            files += [os.path.join(p, n) for n in sorted(os.listdir(p)) if n.upper().endswith(".BIN")]
        else:
            files.append(p)
    games = {}
    for f in files:
        with open(f, "rb") as fh:
            data = fh.read()
        if not data:
            # The launcher creates the file when the game starts; it stays empty if the game never reached IGR exit
            print("note: %s is empty: that run was not saved (no IGR exit)" % f, file=sys.stderr)
            continue
        prof = Profile()
        prof.add(f, data)
        key = "%s %s" % (prof.game, prof.kind) if merge else f
        if key in games:
            games[key].add(f, data)
        else:
            games[key] = prof
    return games


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("paths", nargs="+", help=".BIN records or folders of them (the card's RIPTGSM folder)")
    ap.add_argument("--runs", action="store_true", help="report every file on its own instead of merging a game's runs")
    ap.add_argument("--csv", help="also write one line per game with the suggested settings")
    args = ap.parse_args(argv)
    try:
        games = load(args.paths, merge=not args.runs)
    except (OSError, ValueError) as e:
        print("error: %s" % e, file=sys.stderr)
        return 1
    for prof in games.values():
        print(prof.report())
        print()
    if args.csv:
        with open(args.csv, "w", newline="") as fh:
            w = csv.writer(fh)
            w.writerow(["game", "runs", "seconds", "main mode", "settings", "warnings"])
            for prof in games.values():
                sug, warn = prof.suggestions()
                main_mode = prof.main_modes()[0] if prof.modes else None
                w.writerow([prof.game, len(prof.files), round(prof.seconds(prof.vblanks)),
                            "%dx%d" % (main_mode["geo"]["width"], main_mode["height"]) if main_mode else "",
                            " ".join("%s=%s" % (k, v) for k, v, _ in sug), "; ".join(warn)])
    return 0


if __name__ == "__main__":
    sys.exit(main())
