# Deadpool's Head - Bluetooth controller

Make Hasbro's interactive **Deadpool's Head** toy (model E6981) say any of
his built-in lines and move, straight from a computer over Bluetooth. No phone app needed.

- [`deadpool.py`](deadpool.py) - one small Python script with a command prompt
- [`QUOTES.md`](QUOTES.md) - all 612 built-in sequences, by category
- [`CLIPS.md`](CLIPS.md) - all 658 audio clips, and which sequence plays the same line
- [`sequences.tsv`](sequences.tsv) - sequence number -> name (the script uses it)

Unofficial fan project. Not affiliated with or endorsed by Hasbro or Marvel. Deadpool and
Marvel are trademarks of Marvel; the toy, its voice lines and its app belong to Hasbro and
Marvel. This repository contains none of the toy's audio, app or firmware: only code
written for it and notes on how it talks over Bluetooth.

> **Why there's no quote list:** I've transcribed every line the toy says, but I've
> deliberately left that out of this repository to avoid copyright problems. The lines are
> Hasbro's and Marvel's script, so the lists here give only numbers and the toy's own
> names. If you own the toy, you can [ask for the full list](#full-transcripts).

## Quick start

You need Python 3.9+ and a computer with Bluetooth LE (Windows, macOS or Linux).

1. Get the code and install the one dependency ([bleak](https://github.com/hbldh/bleak)):

   ```
   git clone https://github.com/KriyenKP/deadpool-ble.git
   cd deadpool-ble
   pip install -r requirements.txt
   ```

2. Turn the head on, and close the official app on your phone (the toy accepts only one
   Bluetooth connection at a time).

3. Run the script:

   ```
   python deadpool.py
   ```

   It finds the toy (it advertises as `WilsonBLE`), connects and logs in. Wait for
   `AUTH -> authenticated`. If it stays `not authenticated`, see [Pairing](#pairing).

4. Type commands at the `>` prompt:

   | Try this | What happens |
   |---|---|
   | `seq 330` | He says a line and moves his head |
   | `seq 555 ; talk 3` | A line, then 3 seconds of extra jabbering |
   | `play 7` | A clip, sound only |
   | `talk 5` | Mouth and head move, no sound |
   | `batt` | Battery level |
   | `help` | Every command |
   | `quit` | Disconnect and exit |

   ```
   > seq 330
   SEQUENCE 330 MakeMeDo_01 finished
   > batt
   BATTERY -> 64%
   ```

Pick other lines from [QUOTES.md](QUOTES.md) (sequences) and [CLIPS.md](CLIPS.md) (clips).

## Commands

| Command | What it does |
|---|---|
| `seq <n>` | Play built-in sequence *n*: a voice line plus its movement. This is how the app plays quotes. Numbers are in [QUOTES.md](QUOTES.md). |
| `play <clip>` | Play one audio clip, sound only (clip numbers differ from sequence numbers). Numbers are in [CLIPS.md](CLIPS.md). |
| `say <clip> [side=3]` | Play a clip with a talking motion that stops when the clip ends. |
| `talk [secs=5] [side=3]` | Talking motion only, no sound. About 1 in `side` moves is a head tilt and blink (`0` = never). |
| `halt` | Stop all movement. |
| `motor <m> <state> <power> <dir>` | Drive a motor directly. `m` 0 = head (left-right tilt, blink), 1 = body (jaw, nod forward-back). `state` 0 run, 1 brake, 2 coast. `power` about 30-50 (20 is too weak to move). `dir` 0 or 1. Always follow a run with a brake or coast. |
| `goto <m> <dir> <power> <pos>` | Move a motor to a position. Only `pos` 0 (home) is known to work. |
| `burst <m> <ms> [power=40]` | Short move: run for `ms`, then brake. Under about 700 ms barely shows. |
| `mode <n>` | Set the next mode: 0 Default, 1 Bathroom, 2 Fridge, 3 Bed, 4 Party, 5 Nighttime, 6 Captive, 7 "What mode is this", 8 Custom. |
| `getmode`, `batt`, `fw` | Ask for the current mode, battery level or firmware version. |
| `raw <hex>` | Send raw bytes, for example `raw 17004a01`. |
| `quiet` | Show or hide the chatty light and cam-position reports (hidden by default). |
| `reset` | Disconnect and reconnect. |
| `help`, `quit` | |

Chain commands on one line with `;`, for example `seq 555 ; talk 3`. Sending a new line
while one is playing queues it.

The toy also reports what happens to it: `MOUTH_TOUCHED`, `MOUTH_RELEASED`, `PICKED_UP`,
`PUT_DOWN`, `TILT_ON`/`TILT_OFF` and `LOUD_NOISE` (a clap or shout).

## Pairing

The toy has no real security: it accepts a 6-byte ID and remembers the IDs it has paired
with. The script makes a random ID on first run and keeps it in `deadpool_id.txt` (ignored
by git; it is yours, keep it private).

- An ID the toy already knows logs in straight away.
- A **new** ID may stay `not authenticated`. The phone app gets through a short pairing
  step on its first connect, and that step hasn't been worked out yet. The method known to
  work is to reuse the ID your phone's app already paired with: `--auth-id <12 hex>`.
  The app sends it as the first 12 hex characters of the phone's device ID; you can read
  it from a Bluetooth HCI snoop log of the app connecting (the bytes after `04 01`).

If you work out the pairing step, please open an issue or a pull request.

## Protocol notes

- Service `7cd80aa0-b9ec-42cb-9ace-10389f7e2576`. Write commands to `7cd801b0-...`
  (write without response) and subscribe to notifications on `7cd802b0-...`.
- Every message is `[opcode][payload...]`, with no length byte or checksum.
- Login: `04 00 <id>` (check), then `04 01 <id>` (request). The toy answers `04 01` when
  logged in. Keepalive `50 8d` every 5 seconds.
- `17 00 <lo> <hi>` plays sequence *n*; `10 <lo> <hi>` plays clip *n*. The toy reports
  `17 00 <n>` / `17 02 <clip>` when a sequence / clip **finishes**, not when it starts.
- `14 m s p d` runs a motor; `19 m d p pos` moves it to a position.
- `21 <code>` is an input event (codes above); `20 <b1> <b2>` is a motion-sensor stream
  sent while a motor turns; `22 <level>` is the battery (0-255).
- The toy sometimes ignores a motor command sent less than about a second after the
  previous one. `burst` resends once if nothing moved.
- He sometimes falls into his own nonstop babble loop. A reconnect (`reset`) or power
  cycle stops it.

## Full transcripts

Every sequence and clip has been played on the toy and transcribed, so you can pick lines
by what he says. Those lists are not published here, because the lines are Hasbro's and
Marvel's script. If you own the toy and want them for personal use,
[open an issue](../../issues/new?template=transcripts.md).

## License

The code and notes in this repository are under the [MIT License](LICENSE). That covers
only the work in this repository, not the toy or anything Hasbro or Marvel own.
