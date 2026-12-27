# Interactive playtests on Windows

Use this to check what happened after an input, then choose the next one. It uses
the same game coordinates and primary surface as [the timed tests](chaosisland.md#test-aids-cihost).
Ordinary launches never open a control channel.

## Start a session

Build `cihost.exe` with `build_ci.bat` and import your copy of Chaos Island as usual.
Use Python 3.10 or newer on Windows. The stdio server uses the standard library.
Register a command like this in your MCP client, replacing the three local paths.

```json
{
  "mcpServers": {
    "chaosbumps": {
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

`--game` takes the same data directory as the host. Use a trusted local build and
game copy. Each server owns a single muted game on a separate Windows desktop.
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
| `key` | `vk` 1–255 | Post key down and up. Escape is 27. |
| `hold`, `release` | `vk` 1–255 | Change the state the game polls, without posting a key. Release every held key after using it. |
| `blur`, `focus` | | Simulate loss and return of focus, as in `--unfocus`. |
| `wait` | `wait_ms` | Let the game run. |

Every action also accepts a delay afterward (`wait_ms`, default 200, up to
10,000 per action and 30,000 total). A batch is checked before sending any
input. The game can still exit partway through a batch.

## Direct use and checks

`cihost --playtest FRAME.bmp --mute --settings TESTDIR --logs TESTDIR GAMEDIR`
takes one command per line on redirected stdin. Use a fresh test directory.
Wait for `playtest ready` on stderr. Send e.g. `click 159 223`, `key 27`,
`hold 16`, `release 16`, `blur`, `focus` or `frame`. Each replies with
`playtest ok MS` or `playtest error MS` on stderr. The parent handles delays.
`frame` replaces the fixed output file. `close` or EOF requests an ordinary
window close. Do not mix interactive input with timed input. Direct launches
use the current desktop. The Python server creates the separate desktop.

Run `python -B tools/test_playtest.py` without game files. For a live check,
start a session, reach the main menu, hold 16, 17 and 81, tap 87, then
release those keys. The [Direct Load picker](chaosisland-oddities.md) should
open. Wait for the list, select a row, and double-click it. Stop the test and
verify that the normal launcher still uses your usual settings.
