# Playing optional HD movies on Windows

The Windows hosts can show locally prepared pictures for Smacker movies. The game still opens its own movie, plays its own sound and decides when to start, skip or stop. **Use local HD movies** starts unchecked for each game. The emulator and the native HorrorLand player keep their usual playback.

## Make a movie

Start with the game's imported files. Use an external Python 3.10+ environment. Listing movies needs only Python. Rendering uses NumPy, OpenCV and PyAV with Smacker decoding and libx264 encoding. No Python, GPU model or external player is needed when you play.

The commands below run from the project root in PowerShell with the default import and settings paths. For custom installations, point `--out` at the directory containing that game's `settings.ini`. Keep everything you generate out of the source tree.

```powershell
$games = Join-Path $env:LOCALAPPDATA 'ChaosBumps\Games'
$config = Join-Path $env:APPDATA 'ChaosBumps'
$disc = Join-Path $games 'ChaosIsland\data\DISK1.CFS'
python tools/restore_movie.py $disc
python tools/restore_movie.py $disc --movie intro.smk --out "$config\ChaosIsland"
```

For **Attack of the Mutant**, supply an individual Smacker file.

```powershell
python tools/restore_movie.py "$games\Mutant\data\1.SMK" --out "$config\Mutant"
```

On the [four-game branch](https://github.com/CodaLilitari/chaosbumps-engine/tree/combined/four-games), try **Small Soldiers** with the full-size opening selected.

```powershell
python tools/restore_movie.py "$games\SmallSoldiers\data\CD.CFS" --movie ss_intro.smk --out "$config\SmallSoldiers"
```

Open **Options → Display**, check **Use local HD movies** and start the game. For interlaced films, leave **Deinterlace videos** checked. F9 switches to the game's black scan lines and back. Turn off the HD option and restart to restore the usual presentation. The equivalent ini setting is `restoredmovies=1`.

## Choose the treatment

- **clean** is the default. It aligns neighbouring frames, limits their contribution when colours or movement disagree and smooths low-contrast palette noise. It resizes the picture to its intended proportions. The result keeps the original number of frames.
- **general** also estimates detail with the two general x4v3 networks. Use a CUDA-capable PyTorch installation and your own trusted copies of `realesr-general-x4v3.pth` and `realesr-general-wdn-x4v3.pth` from [Real-ESRGAN v0.2.5.0](https://github.com/xinntao/Real-ESRGAN/releases/tag/v0.2.5.0). Review the model terms before use. The tool checks the files' SHA-256 digests before loading them. It downloads nothing.
- For the half-height clips the neural pass combines a prediction from the original stored rows with one from a square-pixel view. This limits the staircase effect of doubling the rows first. Colour correction and a hold on unchanged neighbourhoods help with drift and shimmer. Fine lines and faces may change. Compare with the original before deciding which you prefer.

```powershell
python tools/restore_movie.py $disc --movie intro.smk --method general --weights "C:\Models\RealESRGAN" --out "$config\ChaosIsland" --replace
python tools/restore_movie.py $disc --movie intro.smk --out "$config\ChaosIsland" --check
```

Each command works on one movie. Existing results are checked and left in place unless you pass `--replace`. Use `--width 1280`, `1440` or `1920` to override the default size. Use the same width when verifying a custom result. A width that would require rounding an odd height is rejected. The 640 × 240 and 640 × 172 interlaced clips have 480 and 344 display rows respectively.

The local `Movies` folder contains one silent H.264 MP4 per conversion. A final MP4 `free` box records the source CRC-32, byte length, stored dimensions, flags, frame count and timing, the output dimensions and a checksum over the preceding bytes. Checksums catch mismatches and accidental damage. Only use trusted local files. The converter decodes the result to check every timestamp and the duration before installing it. It keeps a small window of frames in memory. Leave at least 1 GiB free in addition to the expected file size.

## What to check

| Original movie | Local picture | Frames | Approximate size from a neural run |
| --- | --- | ---: | ---: |
| Small Soldiers, `ss_intro.smk` | 1440 × 1080 | 1,322 | 81 MiB |
| Chaos Island, `intro.smk` | 1440 × 1080 | 1,555 | 65 MiB |
| Attack of the Mutant, `1.SMK` | 1280 × 960 | 4,045 | 223 MiB |
| Chaos Island, `ship_beach.smk` | 1920 × 1032 | 1,067 | 96 MiB |

The player fits the film to the window without cropping. On a 1920 × 1080 surface the ship sequence occupies the full width with 24 pixels above and below. The 4:3 pictures stay centred. Maps, menus, hit testing, diagnostic `--shot` images and primary-surface recordings still use the original game coordinates and pixels.

Media Foundation decodes the file installed for that movie. The first picture is prepared before the game's clock starts. A missing decoder, file mismatch, non-sequential seek or bad frame falls back to the original. The log records opening and playback errors. To free space, remove only the generated MP4s you no longer want while the game is closed.

Run `python -B tools/test_restore_movie.py` for synthetic checks without any game files. To check real playback, watch the opening, switch scan lines twice where supported, skip to the menu and start a game. Repeat with the option disabled. This is a fork feature and applies to Smacker sequences only.
