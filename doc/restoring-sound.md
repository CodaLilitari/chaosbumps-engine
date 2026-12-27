# Optional local sound replacements

In **Options → Game**, **Use local sound replacements** starts off for each game. Turn it on after preparing a bank, then start the game. To go back to the disc audio, clear the box and restart. The equivalent setting is `restoredsound=1` in that game's `settings.ini`.

The player only reads local WAV files. It runs no Python or machine learning at play time. Original game data stays in place. The conversion tool reads an installed copy, and the WAVs it makes belong in your own settings folder. Please keep those files out of source control.

## Try one bank

Use Python 3.10 or newer in a separate environment. Listing uses the standard library. For the non-neural conversion, install NumPy and python-soxr in that environment. These PowerShell commands run from the project directory with a default Windows import.

```powershell
$games = Join-Path $env:LOCALAPPDATA 'ChaosBumps\Games'
$settings = Join-Path $env:APPDATA 'ChaosBumps'
python tools/restore_sound.py "$games\ChaosIsland\data\disk1.cfs" --bank generic.ast
python tools/restore_sound.py "$games\ChaosIsland\data\disk1.cfs" --bank generic.ast --method soxr --out "$settings\ChaosIsland"
```

Use the actual paths and capitalisation on your machine. On macOS and Linux, look under the [manual's settings folder](../MANUAL.md). The default `Games` folder is beside the individual game settings folders there. With `--settings` or HorrorLand's `--saves`, use that exact game-specific folder as `--out`. Close the game during conversion.

| Game | Input under Games | Selection | Output under settings |
| --- | --- | --- | --- |
| Chaos Island | `ChaosIsland/data/disk1.cfs`, `disk2.cfs` | `--bank generic.ast`, `--bank level1.ast` or a named AUD | `ChaosIsland` |
| Small Soldiers | `SmallSoldiers/data/HD.CFS`, `CD.CFS`, `LEVELS.CFS`, `CANIMS.CFS` | `--bank generic.ast`, `--bank level1.ast` or a named AUD | `SmallSoldiers` |
| Attack of the Mutant | `Mutant/SETUP/goose2.exe` | Embedded PCM WAV resources, read as data | `Mutant` |
| Escape from HorrorLand | `HorrorLand/data/disk1.cfs` or `disk2.cfs` | Maze effects by default. Select a scene explicitly with e.g. `--bank options.gsf` | `HorrorLand` |

You can pass several archives together, repeat `--bank`, or select individual sounds with `--only` and their first eight hex digits from the listing. The tool lists each distinct sound once, with a total WAV byte estimate. `--limit-mib` caps a selection (default 256 MiB). Some short resources are streamed by the original code and will never be substituted.

## Try the high-band recipe

Install SciPy and use an existing trusted [FlashSR inference environment](https://github.com/jakeoneijk/FlashSR_Inference/tree/2292814a7ef74f61a5479c8d96e653d2f90f369d) with PyTorch. Supply the checkout that contains the `FlashSR` directory and a separate directory with `student_ldm.pth`, `sr_vocoder.pth` and `vae.pth`. The converter checks all three SHA-256 values before loading weights. It does not download them. The upstream checkout runs as Python code, so review it first.

```powershell
python tools/restore_sound.py "$games\ChaosIsland\data\disk1.cfs" --bank level1.ast --method flashsr --out "$settings\ChaosIsland" --flashsr "D:\tools\FlashSR_Inference" --weights "D:\models\flashsr"
```

Adapt the example model paths. CUDA is the default. `--device cpu` selects the slower CPU path. For an A/B comparison, convert the same bank twice using different output folders. With a single folder, `--replace` permits a change of recipe on a previously generated, unmodified file. Re-running a conversion verifies completed files and skips them. Each file has a JSON receipt under `Sound/recipes` with the input digest, seed, recipe version, output digest and quality measurements.

### What changes

- The reference uses SoXR VHQ to resample to 44,100 Hz with up to 1.5 percent peak headroom. It preserves channel count and rounds the frame count once, half up.
- For mono clips from 8 to 24 kHz and at least 50 ms long, the optional recipe conditions a 48 kHz copy for one-step prediction. It centres short sounds and overlaps long sounds by half a second. The original PCM determines the seed. Output can vary with hardware and the inference environment.
- Only high frequencies from the estimate are added to the reference. The high-pass starts at 0.515 times the source sample rate. A 20 ms envelope limits the addition to 8.2 percent of local RMS. The addition tapers at the ends and in quiet passages. Intermediate 48 kHz predictions stay in memory.
- After 16-bit quantisation, tests check the original band, gain, onset, transient and peak. Weak additions below −58 dB relative to the reference, excessive changes, stereo, very short and quiet clips keep the SoXR version. Listen for errors before deciding whether to keep an enhancement. A model can invent detail.

## Playback and file format

The original buffer identifies a replacement. The name is `Sound/<crc32>-<bytes>-<rate>-<bits>-<channels>.wav`. Use lowercase eight-digit hex for the standard CRC-32 of the source PCM and decimal for the other inputs. This is an identification and damage check.

A file is a 44-byte canonical little-endian PCM WAV header, interleaved signed 16-bit samples at 44,100 Hz, and a final `cbid` RIFF chunk. Its eight payload bytes are two little-endian 32-bit values, the source PCM CRC-32 and the output PCM CRC-32. The RIFF length includes the chunk. The data length excludes it. Output frames must equal `floor((source_frames * 44100 + floor(source_rate / 2)) / source_rate)`. The maximum source length is 20 seconds.

DirectSound plays complete one-shots using the original cursor, pitch, pan, volume and focus logic. Duplicate buffers share a replacement. Writing through either invalidates it. Ring buffers, loops and Smacker audio remain on their original paths. HorrorLand uses a 44,100 Hz mono output clock while enabled, including for `--raw` captures. Its supported sounds are in-memory 22,050 Hz mono effects and maze effects. The script clock and token pickups are unchanged. A missing or invalid WAV leaves that cue on its original data.

To reclaim space, remove a generated WAV and its matching receipt. The importer, saved games and source archives need no changes.
