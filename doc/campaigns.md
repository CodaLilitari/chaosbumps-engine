# Campaign playtests

The Windows runs reached ten mission victories across the English editions of
[Small Soldiers](smallsoldiers.md) and [Chaos Island](chaosisland.md).
The furthest run reached **Transmission Tune-In**, the ninth Commando Elite
mission. All three campaigns still need an end-to-end check.

| Campaign | Difficulty | Wins | Furthest point reached through the campaign |
| --- | --- | ---: | --- |
| Commando Elite | Beginner | 8 of 10 | Transmission Tune-In, past the first minefield and approaching the fans |
| Gorgonites | Beginner | 1 of 10 | Market Mischief, entered from the restored campaign map |
| Chaos Island | Easy | 1 of 10 | Mission 2, with Ian and Sarah after reloading |

## What the tests covered

The [playtest controls](playtest.md) sent mouse and keyboard input to the
original programs running under the hosts. Each win required the game's own
objectives and result screen. After each win the game wrote a campaign save.
A fresh process loaded a byte-identical copy and displayed the next mission
or the updated campaign map. The [save hashes](campaign-saves.csv) identify
these particular runs. Other playthroughs can produce different saves.

The separate level picker checks opened all 72 regular mission and difficulty
combinations, including both Expert campaigns and the Medium and Hard
Chaos Island routes. Opening a level only checks that it loads. San Diego
also opened through the picker. Its campaign unlock remains unverified.

## Commando Elite on Beginner

The game offered a choice of missions after Homestead Havoc. This table
follows the order played. The mission numbers match the level files.

| Mission | Gameplay observed |
| --- | --- |
| 1. Homestead Havoc | Destroyed the telephone. The victory movie led to a map with three choices. |
| 3. A Hilltop Hideout | A reload after defeat restored the bridge inventory. Completed the bridge, rescued Butch and started the pump. |
| 2. Residential Ruckus | Destroyed four toy generators and freed Kip. The squad limit rose to five. |
| 4. Sore Losers | Freed Nick Nitro with the tennis ball launcher and delivered all three supplies to the wagon. |
| 5. Air-Pollution Solution | Carried the pump handle through the steam traps after reloading, drained the spill and activated all four vats. |
| 6. Control Room Conquest | Recovered dropped passes, opened the control room and used the four readers. The next movie led to three new mission choices. |
| 7. Getting Pumped Up | Recruits used the shortcut after a reload. The squad opened the generator room and switched on the generator. |
| 8. Some Assembly Required | Held the traffic switch, recovered a dropped chip, raised the cart to reach the number pad and brought back the tube. Installing all three parts completed the transmitter. |
| 9. Transmission Tune-In | The eight-win save reopened with this mission available. The squad cleared the first generator and crossed the spikes in single file. Saved during the fight near the fans. The mission remains in progress. |

The Commando run used the Small Soldiers playtest host from
`a831b233dd641937faec207d74e9e8526cf7cfb8`. One request timed out near
the western minefield in Getting Pumped Up. After reloading the same save,
two attempts to replay the same five input batches both returned frames.
The cause is unresolved. The timeout alone does not establish a game crash.

## Other opening missions

In **Townhouse of Trouble** the Gorgonites powered up the computer. The
victory movie played and the campaign map reopened from the saved game.
In **Find Sarah Harding** the Easy run scored 200 points. The restored
campaign advanced to Mission 2 and Sarah responded to movement orders.
