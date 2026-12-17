# GSM "Profile only" (the `gsmprofile` configuration)

A test build for finding the right GSM settings for a game. With **Profile only** ticked on a game's GSM page,
the game runs at its own video mode (usually 480i) and GSM changes nothing. GSM's GS breakpoint records what
the game asks of the GS, and the record is saved to the memory card when you leave the game.

```sh
python tools/build_edition.py riptopl --configuration gsmprofile
```

## Using it

1. Game settings > GSM: tick **Profile only (record, change nothing)**. It overrides Enable GSM while it is on and
   stays on until you untick it.
2. Play the parts that matter: boot logos, menus, gameplay, FMVs.
3. Leave with the IGR combo (L1+L2+R1+R2+Start+Select, or your own). The record is written to
   `mc0:/RIPTGSM/<game ID>_<n>.BIN` (mc1 when slot 1 has no card). Every run gets the next number, 1 to 9, so nothing
   is overwritten until the ninth. RiptOPL picks the card and number, and creates the folder and an empty file, when
   the game starts; the exit only fills that file in. An empty file is a run that never reached the exit (powered
   off, or a hang): the script skips it.
4. Copy `RIPTGSM` to a PC and run `python3 tools/gsm_profile.py RIPTGSM/` (add `--csv compat.csv` for a list).
   The runs of a game are merged into one report with suggested settings.

Not with: Mode 6 (Disable IGR, no exit to save on), physical discs (no GSM), Neutrino launches (another core).
The build has no in-game menu, which keeps ee_core's memory free for the recorder.

## What is recorded (1 KB, `ee_core/include/gsm_profile.h`)

- **Header:** game ID, RiptOPL version, `rom0:ROMVER`, the GS revision and ID (CSR bits 16-31), the compatibility
  modes, and the GSM settings stored for the game (shown, not applied).
- **SetGsCrt calls:** each distinct (interlace, mode, ffmd), how often, and when first.
- **Display modes:** each distinct (PMODE, SMODE2, DISPLAY1, DISPLAY2), with the frames it was on screen (counted
  from IGR's VBlank handler, so from the game's first pad open), its writes, and the code address that set it.
- **Other registers:** distinct values of SMODE1, SRFSH, SYNCH1/2, SYNCV and DISPFB1/2 (framebuffer page ignored).
- **Write places:** each (code address, register) that writes the GS, with a count and its context.
- **CSR reads:** each (code address, load width) with a count and its context: from an interrupt handler
  (`Status.EXL` set, only seen with BPC.DXE, the Silent Hill 2 FMV case), the kernel, or the game's threads.

Accesses to offset 0 of a register are seen (DABM `0x1FFFEF0F`, as GSM always used): a game that reads CSR.FIELD
with a byte load at `0x12001001` is not.

## How it works

Profile mode is GSM's passive tracker (`TRACK_ONLY`, as RetroAchievements cards use) plus `PROFILE`: reads are
trapped too, with DXE, and every write, CSR read and SetGsCrt call goes through `gsm_profile.S` before passing on
unchanged. The launcher reserves the record after the modules in module storage and fills its header. On IGR
exit, after the IOP reboot, ee_core copies it to the IOP and loads `gsmprof.irx`, which writes it with the ROM
card driver (like the freeze report). No formatting happens on the console.

Space: the recorder adds about 2 KB to ee_core, and leaving out the in-game menu frees about 9 KB, so this build
has more ram84 headroom than the standard one. ee_core's link guard (3 KB of stack above the IGR stack) still
checks it. Every other configuration is built byte for byte as before.
