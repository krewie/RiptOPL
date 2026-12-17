# GSM "Profile" (the `gsmprofile` configuration)

A test build for finding and checking GSM settings for a game. With **Profile** ticked on a game's GSM page, GSM's
GS breakpoint records what the game asks of the GS, and the record is saved to the memory card when you leave the
game. What runs depends on Enable GSM:

| Enable GSM | Profile | What happens | File tag |
|---|---|---|---|
| off | on | Native run: the game runs at its own mode, GSM changes nothing. The script suggests settings | `NAT` |
| on | on | GSM run: GSM applies the game's settings; the record also keeps what GSM set the GS to send and the VBlank rate the console really produced. The script checks them | the output mode: `480P`, `576P`, `720P`, `1080I`, `1080P`, `NTSC`, `PAL`, `VGA` |
| either | off | Normal play, nothing recorded | |

```sh
python tools/build_edition.py riptopl --configuration gsmprofile
```

## Using it

1. Game settings > GSM: tick **Profile (record to memory card)**. It stays on until you untick it.
2. Play the parts that matter: boot logos, menus, gameplay, FMVs. Leave Debug Colors off: their BGCOLOR writes take
   places in the tables.
3. Leave with the IGR combo (L1+L2+R1+R2+Start+Select, or your own). The record is written to
   `mc0:/RIPTGSM/<game ID>_<tag>_<n>.BIN` (mc1 when slot 1 has no card). Each tag counts on its own, 1 to 9, so
   nothing is overwritten until the ninth run of that kind. RiptOPL picks the card and number, and creates the folder
   and an empty file, when the game starts; the exit only fills that file in. An empty file is a run that never
   reached the exit (powered off, or a hang): the script skips it.
4. Copy `RIPTGSM` to a PC and run `python3 tools/gsm_profile.py RIPTGSM/` (add `--csv compat.csv` for a list).
   Runs are merged per game and kind: one report for the native runs, one for each GSM output mode.

The usual order: a native run first, set the suggested settings, then a GSM run to check what the console sends.

Not with: Mode 6 (Disable IGR, no exit to save on), physical discs (no GSM), Neutrino launches (another core).
The build has no in-game menu, which keeps ee_core's memory free for the recorder.

## What is recorded (1280 bytes, `ee_core/include/gsm_profile.h`, layout version 2)

- **Header:** game ID, RiptOPL version, `rom0:ROMVER`, the GS revision and ID (CSR bits 16-31), the compatibility
  modes, the game's GSM settings, whether GSM was applied, and the file's tag.
- **SetGsCrt calls:** each distinct (interlace, mode, ffmd) the game asked for, how often, and when first.
- **Display modes:** each distinct (PMODE, SMODE2, DISPLAY1, DISPLAY2) the game wrote, with the frames it was on
  screen (counted from IGR's VBlank handler, so from the game's first pad open), its writes, and the code address
  that set it.
- **Other registers:** distinct values of SMODE1, SRFSH, SYNCH1/2, SYNCV and DISPFB1/2 (framebuffer page ignored).
- **Write places:** each (code address, register) that writes the GS, with a count, its context and the raw COP0
  Status the trap saw.
- **CSR reads:** each (code address, load width) with a count, its context and the raw Status: from an interrupt
  handler (`Status.EXL` set, only seen with BPC.DXE), the kernel, or the game's threads.
- **VBlank timing:** every VBlank interval timed with the CPU's cycle counter (COP0 Count, 294.912 MHz): the sum
  over regular intervals (1/100 s to 1/20 s), their number, and the shortest and longest of all. The script turns
  it into the refresh rate the console produced and compares it with what the mode should give.
- **GSM output (GSM runs):** GSM's target registers (PMODE ... DISPLAY2, with DISPLAY as adapted to the game's last
  write) and the SetGsCrt GSM made in the game's place.

Accesses to offset 0 of a register are seen (DABM `0x1FFFEF0F`, as GSM always used): a game that reads CSR.FIELD
with a byte load at `0x12001001` is not.

## How it works

A native run is GSM's passive tracker (`TRACK_ONLY`, as RetroAchievements cards use) plus `PROFILE`: reads are
trapped too, with DXE, and every write, CSR read and SetGsCrt call goes through `gsm_profile.S` before passing on
unchanged. In a GSM run, `PROFILE` sits on GSM's normal path: the game's values are recorded, then GSM rewrites
them as always, and the breakpoint keeps GSM's own choice (DXE only with FIELD Flipping), so the run shows GSM as it
really runs. The launcher reserves the record after the modules in module storage, fills its header and picks the
card file. On IGR exit, after the IOP reboot, ee_core writes the counts, the timing and GSM's output into it,
copies it to the IOP and loads `gsmprof.irx`, which writes it with the ROM card driver (like the freeze report).
No formatting happens on the console.

Space: the recorder adds about 2 KB to ee_core, and leaving out the in-game menu frees about 9 KB, so this build
has more ram84 headroom than the standard one. ee_core's link guard (3 KB of stack above the IGR stack) still
checks it. Every other configuration is built byte for byte as before.
