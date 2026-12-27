# Interactive playtests on Windows

Use this to check what happened after an input, then choose the next one. It uses
the same game coordinates and primary surface as [the timed tests](chaosisland.md#test-aids-cihost).
Ordinary launches never open a control channel.

For all four games in one checkout, build from
[combined/four-games](https://github.com/CodaLilitari/chaosbumps-engine/tree/combined/four-games).
That branch includes the Small Soldiers host. The earlier upstream Chaos
Island playtest host needs the fork's input changes to support `drag`.

## Start a session

Import your game as usual. Build the host from this branch. The Python 3.10+
stdio server needs only the standard library on Windows.

| Game | Build | `--host` | `--game` |
|---|---|---|---|
| Chaos Island | `build_ci.bat` | `build/x86/cihost.exe` | Imported Chaos Island directory including `setup/CIsland.exe` |
| Attack of the Mutant | `build_mu.bat` | `build/x86/muhost.exe` | Imported Mutant directory including `SETUP` |
| Escape from HorrorLand | `build.bat` | `build/chaosbumps.exe` | Imported HorrorLand directory or its `data` directory |
| Small Soldiers, when built with its separate game support | `build_ss.bat` | `build/x86/sshost.exe` | Imported Small Soldiers directory |

Register one server per title in a client such as Claude Desktop. Replace the
three local paths below. Give each server a different name. The executable
name selects the controls. The agent cannot change the executable, game,
save folder or starting scene.

```json
{
  "mcpServers": {
    "chaos-island": {
      "command": "python",
      "args": [
        "-B", "D:/src/chaosbumps-engine/tools/playtest_mcp.py",
        "--host", "D:/src/chaosbumps-engine/build/x86/cihost.exe",
        "--game", "D:/Games/ChaosIsland"
      ]
    }
  }
}
```

Use a trusted local build and game copy. Each server owns a single muted game on a separate Windows desktop.
The desktop keeps pop-ups and input away from your desktop. The game still runs
as your Windows account. It can run code and access files with your permissions.

The server uses a fresh temporary folder for settings, saves, logs and one frame.
Stop and start the game within the same session to test a reload. Closing the server
removes this folder. To keep it, pass `--keep D:/Tests`. The server creates a new
subdirectory there, printing its path on stderr. Keep test folders out of Git.
Frames returned to your client show the game, so use a client you trust with them.

## Tools

- `playtest_start` starts the configured host. The clock runs between calls.
- `playtest_frame` returns a 640 × 480 PNG and elapsed milliseconds. A new host
  may need a moment to create its first surface.
- `playtest_step` sends an array of up to 32 actions and returns a frame. If
  a menu is still opening, wait before clicking it. Input is asynchronous.
- `playtest_stop` asks the test host to close and reports if it had to end it
  after the timeout. Exiting the client also closes the child.

For example, to select Ian near the start of the first Easy mission and check
the selection box without the pointer covering it, call `playtest_step` with

```json
{
  "actions": [
    {"type": "click", "x": 159, "y": 223, "wait_ms": 400},
    {"type": "hover", "x": 294, "y": 269, "wait_ms": 560}
  ]
}
```

| Action | Fields | Effect |
|---|---|---|
| `hover`, `click`, `right`, `double` | `x` 0–639, `y` 0–479 | Move the test pointer and optionally click. The origin is the top left. |
| `drag` (Chaos Island and Small Soldiers) | `x`, `y`, `end_x`, `end_y` | Hold the left button from one corner of a selection box to the other. Both corners use the same game coordinates. |
| `key` | `vk` 1–255 | Post key down and up. Escape is 27. |
| `hold`, `release` | `vk` 1–255 | Change the state the game polls, without posting a key. Release every held key after using it. |
| `blur`, `focus` | | Simulate loss and return of focus, as in `--unfocus`. |
| `wait` | `wait_ms` | Let the game run. |
| `press` (Mutant) | `vk`, `duration_ms` 1–2000 | Hold a movement key and send key repeats. |
| `move` (Mutant) | `dx` −320–320, `dy` −240–240 | Send a raw mouse delta from the centre of the 3D view. |

Every action also accepts a delay afterward (`wait_ms`, default 200, up to
10,000 per action). The 30,000 ms batch limit counts these delays, key
press durations and 370 ms per drag. A batch is checked before sending any
input. The game can still exit partway through a batch.

### Selecting a group

In Chaos Island's first Easy mission, with the camera still at the landing
site, try the following `playtest_step`. Check for a green bar under each of
the three people before sending a movement order.

```json
{
  "actions": [
    {"type": "drag", "x": 60, "y": 128, "end_x": 401, "end_y": 340, "wait_ms": 400},
    {"type": "hover", "x": 547, "y": 410}
  ]
}
```

For Small Soldiers, use the same action with a box around the squad. For
example, `{"type": "drag", "x": 324, "y": 189, "end_x": 460, "end_y": 354}`
selects units in the lower right of the play area. Adjust the corners if the
squad has moved. The direct host command is `drag 324 189 460 354`.

### The Goosebumps games

**Attack of the Mutant** polls Escape during movies. Try `hold` with `vk`
27 and `wait_ms` 240, then `release` it. Use the 640 × 480 coordinates of
the open comic book to pick a menu item. In the first courtyard, use

```json
{
  "actions": [
    {"type": "press", "vk": 38, "duration_ms": 1100, "wait_ms": 300},
    {"type": "move", "dx": 84, "dy": 0, "wait_ms": 350}
  ]
}
```

**Escape from HorrorLand** starts at the intro. The operator can add
`"--scene", "bb310.gsf"` to the server arguments to start in the forest.
Use `key` 27 to open Options, then `hover` at (306, 210) to check
Continue before clicking. Try `wv100.gsf` for a panorama. The game's
own scripted camera movements can take priority over input.

HorrorLand accepts `click`, `hover`, `key`, `hold`, `release` and `wait`.
Tap letters, digits, arrows, Space (32), Escape (27), End (35),
Backspace (8) or Enter (13). Hold and release left (37) or right (39)
to pan. In the tank and mazes use the arrows or WASD. The tank also
polls Shift (16). In a maze, hover to steer, click or tap Space to
act, and press Escape or End to leave. The player reads one command
per rendered picture, even during videos.

## Direct use and checks

`cihost --playtest FRAME.bmp --mute --settings TESTDIR --logs TESTDIR GAMEDIR`
takes one command per line on redirected stdin. Use a fresh test directory.
Wait for `playtest ready` on stderr. Send e.g. `click 159 223`, `key 27`,
`hold 16`, `release 16`, `blur`, `focus` or `frame`. Each replies with
`playtest ok MS` or `playtest error MS` on stderr. The parent handles delays.
`frame` replaces the fixed output file. `close` or EOF requests an ordinary
window close. Do not mix interactive input with timed input. Direct launches
use the current desktop. The Python server creates the separate desktop.

Use the same commands with `muhost` (also `press 38 1100` and `move 84 0`).
For the SDL player, pipe commands to
`chaosbumps DATADIR [SCENE.gsf] --windowed --saves TESTDIR --playtest FRAME.bmp`.
This mode skips the audio device. To exercise the mummy maze directly,
use `vk600.gsf --maze maze10.maz,19` in place of the scene.

Run `python -B tools/test_playtest.py` without game files. For a live check,
start a session, reach the main menu, hold 16, 17 and 81, tap 87, then
release those keys. The [Direct Load picker](chaosisland-oddities.md) should
open. Wait for the list, select a row, and double-click it. Stop the test and
verify that the normal launcher still uses your usual settings.
