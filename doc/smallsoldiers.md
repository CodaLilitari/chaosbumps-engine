# Small Soldiers: Squad Commander

The 1998 Windows CD uses much of the same machinery as Chaos Island. Its maps use
16-bit colour, its videos use a different part of the Smacker API and the files on
the disc have different names. Its own executable runs the missions, pathfinding,
combat and save system.

## Playing

From a Windows build, run `build_ss.bat` as well as the usual build scripts, then use
**Add Game**. Choose the CD image or the folder with `setup` and `data` in it.
The importer recognises `setup/ssoldier.exe`. It needs `HD.CFS`, `CD.CFS`,
`CANIMS.CFS`, `LEVELS.CFS` and `INDEX.MDI` from `data`. Keep all five together.
The picture comes from `setup/SETUP95.EXE`. The importer reads it as a resource.
There is no need to run Setup.

To try the host on its own, pass it the imported game folder. These commands assume
the default build paths and a Command Prompt in the project folder.

```bat
build_ss.bat
build\cbimport.exe find "D:\Discs\Small Soldiers.iso"
build\cbimport.exe import Games Settings ss "D:\Discs\Small Soldiers.iso"
build\x86\sshost.exe --settings "%CD%\Settings\SmallSoldiers" "%CD%\Games\SmallSoldiers"
```

Saves (`SAVEGAME.000` and so on), settings and the game's private registry file
live together. With the launcher, this is the `SmallSoldiers` folder described
in the [manual](../MANUAL.md). F10 controls the pointer lock and F11 switches
between a window and full screen. Shift + F9 keeps the game's own numbered BMP
writer available. F9 on its own switches the black lines in large videos on or off.

## How it runs

- `build_ss.bat` builds the strategy host with `CB_SOLDIERS`. It shares the loader,
  input, sound mixer, decoder, file redirection and display with Chaos Island.
  The Chaos Island patches, text changes and loss diagnostics are excluded.
- `ci_ddraw.c` creates 640 × 480 RGB565 surfaces for this build. Pitches count
  bytes. Lock, blit, colour keys, screen copies and captures all use two bytes per
  pixel. The emulator also handles the 16-bit DIBs used to present the frame.
- `ss_video.c` supplies the four SmackBuffer calls. The buffer holds indices.
  The palette passed back to SmackColorRemap consists of RGB triples at offset
  `0x3c`. A four-byte Windows palette here changes the colours in the next frame.
  The blit converts the indices to RGB565 for the destination surface.
- A new profile selects the 640-wide clips. To check the 320-wide clips in a
  separate profile, pass `--reg LoVideo=1`. The display setting for black lines
  only affects interlaced material.
- On Linux and macOS, the same emulator as the other Windows hosts selects
  `sshost.exe` when started as `smallsoldiers`.

## Checks and limits

Tested with the English CD. The nine imported files total 651,348,212 bytes,
including the optional files. The test executable is 482,304 bytes, CRC-32
`ACCAD4BC`. Other releases may differ.

1. Cancel an import and check the list. Import again, start the game and check
   that it has its own picture, icon and settings.
2. Choose the Gorgonites, Beginner, **Townhouse of Trouble**. Select Archer,
   send him across the room and watch the first fight. Save in Options, restart,
   load the slot and check the unit's position.
3. Choose the Commando Elite and start **Homestead Havoc**. Check that the
   briefing and the room are different.
4. Check the opening video at both sizes. At the larger size, toggle F9 twice.
   In a mission, try Shift + F9 and toggle F11 twice.

Both first missions ran on Windows. The Gorgonite test also covered combat and
saving and loading. Sampled frames of the opening movies were compared against
an independent decode from the same disc. The Linux test used SDL's dummy drivers
under WSL and reached the first Gorgonite mission, moved a unit and exercised
the display keys. Seven Windows imports for the old DirectX warning dialogs
remain unresolved in that emulator. The host supplies the driver settings and
these dialogs were never called in the tests.

The rest of both campaigns, other CD editions and macOS still need testing.
