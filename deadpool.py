#!/usr/bin/env python3
"""
Control Hasbro's Deadpool's Head toy (Bluetooth name "WilsonBLE") from a computer.

Usage:
    pip install -r requirements.txt
    python deadpool.py                      scan, connect and open the command prompt
    python deadpool.py --address <BLE addr>  skip the scan
    python deadpool.py --auth-id <12 hex>   use a specific 6-byte pairing ID

Commands (chain several with ';', e.g.  seq 555 ; talk 3):
    seq <n>               play built-in sequence n (voice line + movement) - see QUOTES.md
    play <clip>           play one audio clip, no movement
    say <clip> [side=3]   play a clip with a talking motion until the clip ends
    talk [secs=5] [side=3]  talking motion only (side = 1 in N moves is a head tilt; 0 = never)
    halt                  stop all movement
    motor <m> <state> <power> <dir>   m 0 head / 1 body; state 0 run / 1 brake / 2 coast;
                                      power ~30-50; dir 0 / 1
    goto <m> <dir> <power> <pos>      move motor to a position (only pos 0 = home is known to work)
    burst <m> <ms> [power=40]         short move: run for ms, then brake
    mode <n>              set the next mode: 0 Default 1 Bathroom 2 Fridge 3 Bed 4 Party
                          5 Nighttime 6 Captive 7 WhatModeIsThis 8 Custom
    getmode | batt | fw   ask for the current mode / battery level / firmware version
    raw <hex>             send raw bytes, e.g. raw 17002a02
    quiet                 show/hide the chatty light and cam-position reports
    reset                 disconnect and reconnect
    help | quit
"""
import argparse
import asyncio
import os
import random
import re
import sys
import time

from bleak import BleakClient, BleakScanner

HERE = os.path.dirname(os.path.abspath(__file__))
DEVICE_NAME = "WilsonBLE"
WRITE_UUID = "7cd801b0-b9ec-42cb-9ace-10389f7e2576"
NOTIFY_UUID = "7cd802b0-b9ec-42cb-9ace-10389f7e2576"

# App -> toy opcodes. Every command is [opcode][args...], written without response.
OP_AUTH = 0x04            # [0x04][0 = check, 1 = request][6-byte id]
OP_PLAY_AUDIO = 0x10      # [0x10][clip lo][clip hi]
OP_MOTOR_RUN = 0x14       # [0x14][motor][state][power][dir]
OP_PLAY_SEQUENCE = 0x17   # [0x17][0x00][seq lo][seq hi]
OP_MOTOR_GOTO = 0x19      # [0x19][motor][dir][power][pos]
OP_REQUEST_MODE = 0x1A
OP_SET_NEXT_MODE = 0x1B
OP_REQ_BATTERY = 0x22
OP_REQ_FIRMWARE = 0x2B
KEEPALIVE = bytes([0x50, 0x8D])  # the app sends this every ~5 s

INPUTS = {0: "MOUTH_TOUCHED", 1: "MOUTH_RELEASED", 2: "PUT_DOWN", 3: "PICKED_UP",
          4: "TILT_ON", 5: "TILT_OFF", 6: "LIGHT", 7: "NO_LIGHT", 8: "HEAD_CAM_POS",
          9: "BODY_CAM_POS", 11: "LOUD_NOISE", 16: "MOTOR_TICK"}
NOISY_INPUTS = {6, 7, 8, 9, 16}
MODES = {0: "Default", 1: "Bathroom", 2: "Fridge", 3: "Bed", 4: "Party", 5: "Nighttime",
         6: "Captive", 7: "WhatModeIsThis", 8: "Custom"}
ID_FILE = os.path.join(HERE, "deadpool_id.txt")


def load_names():
    try:
        with open(os.path.join(HERE, "sequences.tsv"), encoding="utf-8") as f:
            return {int(i): n for i, n in (l.rstrip("\n").split("\t", 1) for l in f if "\t" in l)}
    except (OSError, ValueError):
        return {}


def default_auth_id():
    """A random 6-byte pairing ID, created once and kept in deadpool_id.txt."""
    try:
        with open(ID_FILE) as f:
            return bytes.fromhex(f.read().strip())
    except (OSError, ValueError):
        new = os.urandom(6)
        with open(ID_FILE, "w") as f:
            f.write(new.hex())
        return new


SEQ_NAMES = load_names()


class Deadpool:
    def __init__(self, address=None, auth_id=None):
        self.address = address
        self.auth_id = auth_id or default_auth_id()
        self.client = None
        self.authenticated = False
        self.quiet = True
        self.activity = 0                    # bumps while a motor is really moving
        self.clip_done = asyncio.Event()     # the toy reports a clip when it ENDS
        self.talk_task = None
        self._ka_task = None

    # ---------- connection ----------
    async def connect(self):
        if self.address is None:
            print(f"Scanning for {DEVICE_NAME} ...")
            dev = await BleakScanner.find_device_by_name(DEVICE_NAME, timeout=15.0)
            if dev is None:
                raise RuntimeError(f"{DEVICE_NAME} not found. Is the toy on and in range?")
            self.address = dev.address
        print(f"Connecting to {self.address} ...")
        self.client = BleakClient(self.address)
        await self.client.connect()
        await self.client.start_notify(NOTIFY_UUID, self._on_notify)
        print(f"Connected. Authenticating with ID {self.auth_id.hex()} ...")
        await self._write(bytes([OP_AUTH, 0]) + self.auth_id)   # check
        await asyncio.sleep(0.3)
        await self._write(bytes([OP_AUTH, 1]) + self.auth_id)   # request
        self._ka_task = asyncio.create_task(self._keepalive())

    async def disconnect(self):
        if self._ka_task:
            self._ka_task.cancel()
        if self.client and self.client.is_connected:
            await self.client.disconnect()

    async def _write(self, data):
        await self.client.write_gatt_char(WRITE_UUID, data, response=False)

    async def _keepalive(self):
        try:
            while True:
                await asyncio.sleep(5.0)
                await self._write(KEEPALIVE)
        except asyncio.CancelledError:
            pass

    def _on_notify(self, _sender, data):
        if not data:
            return
        op, p = data[0], data[1:]
        if op == 0x04 and p:
            self.authenticated = p[0] == 1
            print("AUTH ->", "authenticated" if self.authenticated else "not authenticated (see README)")
        elif op == 0x21 and p:
            if p[0] == 16:
                self.activity += 1
            if not (self.quiet and p[0] in NOISY_INPUTS):
                print("INPUT ->", INPUTS.get(p[0], p[0]))
        elif op == 0x22 and p:
            print(f"BATTERY -> {round(p[0] * 100 / 256)}%")
        elif op == 0x17 and len(p) >= 3:
            kind, n = p[0], p[1] | (p[2] << 8)
            if kind == 0:
                print(f"SEQUENCE {n} {SEQ_NAMES.get(n, '')} finished")
            elif kind == 2:
                print(f"CLIP {n} finished")
                self.clip_done.set()
        elif op == 0x1A and p:
            print("MODE ->", MODES.get(p[0], p[0]))
        elif op == 0x20:
            self.activity += 1                # motion telemetry, streams while moving
        else:
            print(f"RX 0x{op:02x}: {bytes(p).hex()}")

    # ---------- commands ----------
    async def play_sequence(self, n):
        await self._write(bytes([OP_PLAY_SEQUENCE, 0, n & 0xFF, n >> 8]))

    async def play_audio(self, clip):
        await self._write(bytes([OP_PLAY_AUDIO, clip & 0xFF, clip >> 8]))

    async def motor_run(self, motor, state, power, direction):
        await self._write(bytes([OP_MOTOR_RUN, motor, state, power, direction]))

    async def motor_goto(self, motor, direction, power, pos):
        await self._write(bytes([OP_MOTOR_GOTO, motor, direction, power, pos]))

    async def burst(self, motor, ms, power=40, stop=1):
        """Start the motor, then brake (stop=1) or coast (stop=2) after ms.
        The toy sometimes ignores a start sent too soon after the last one, so resend once."""
        before = self.activity
        await self.motor_goto(motor, 2, power, 0)
        await asyncio.sleep(0.25)
        if self.activity == before:
            await self.motor_goto(motor, 2, power, 0)
            await asyncio.sleep(ms / 1000)
        else:
            await asyncio.sleep(max(0.0, ms / 1000 - 0.25))
        await self.motor_run(motor, stop, 0, 0)

    async def talk(self, secs, side_every=3):
        """Talking motion: motor 1 moves the jaw and nods; now and then motor 0 tilts and blinks."""
        end = time.monotonic() + secs
        while time.monotonic() < end:
            motor = 0 if side_every and random.random() < 1 / side_every else 1
            await self.burst(motor, random.randint(700, 850), 40, stop=2)
            await asyncio.sleep(random.uniform(0.2, 0.45))

    async def say(self, clip, side_every=3, timeout=20.0):
        self.clip_done.clear()
        await self.play_audio(clip)
        talker = asyncio.create_task(self.talk(timeout, side_every))
        try:
            await asyncio.wait_for(self.clip_done.wait(), timeout)
        except asyncio.TimeoutError:
            pass
        talker.cancel()
        await self.motor_run(0, 2, 0, 0)
        await self.motor_run(1, 2, 0, 0)

    def background(self, coro):
        if self.talk_task and not self.talk_task.done():
            self.talk_task.cancel()
        self.talk_task = asyncio.create_task(coro)

    async def halt(self):
        if self.talk_task and not self.talk_task.done():
            self.talk_task.cancel()
        await self.motor_run(0, 1, 0, 0)
        await self.motor_run(1, 1, 0, 0)


async def run_cmd(dp, line):
    """Run one command. Returns False to quit."""
    m = re.match(r"^([A-Za-z]+)(\d.*)$", line)          # accept 'seq555' as 'seq 555'
    if m:
        line = f"{m.group(1)} {m.group(2)}"
    cmd, *a = line.split()
    cmd = cmd.lower()
    n = [int(x) for x in a if x.lstrip("-").isdigit()]
    try:
        if cmd in ("quit", "exit", "q"):
            return False
        elif cmd == "help":
            print(__doc__)
        elif cmd == "seq":
            await dp.play_sequence(n[-1])                  # 'seq 0 555' also works
        elif cmd == "play":
            await dp.play_audio(n[0])
        elif cmd == "say":
            dp.background(dp.say(n[0], n[1] if len(n) > 1 else 3))
        elif cmd == "talk":
            secs = float(a[0]) if a else 5.0
            dp.background(dp.talk(secs, n[1] if len(n) > 1 else 3))
        elif cmd == "halt":
            await dp.halt()
        elif cmd == "motor":
            await dp.motor_run(*n[:4])
        elif cmd == "goto":
            await dp.motor_goto(*n[:4])
        elif cmd == "burst":
            await dp.burst(n[0], n[1], n[2] if len(n) > 2 else 40)
        elif cmd == "mode":
            await dp._write(bytes([OP_SET_NEXT_MODE, n[0]]))
        elif cmd == "getmode":
            await dp._write(bytes([OP_REQUEST_MODE]))
        elif cmd == "batt":
            await dp._write(bytes([OP_REQ_BATTERY]))
        elif cmd == "fw":
            await dp._write(bytes([OP_REQ_FIRMWARE]))
        elif cmd == "raw":
            await dp._write(bytes.fromhex(a[0]))
        elif cmd == "quiet":
            dp.quiet = not dp.quiet
            print("hiding light/cam reports:", dp.quiet)
        elif cmd == "reset":
            await dp.disconnect()
            await asyncio.sleep(1.0)
            await dp.connect()
        else:
            print("unknown command - type 'help'")
    except (IndexError, ValueError) as e:
        print("bad arguments:", e, "- type 'help'")
    except Exception as e:
        print("error:", e)
    return True


async def main():
    ap = argparse.ArgumentParser(description="Deadpool's Head Bluetooth controller")
    ap.add_argument("--address", help="Bluetooth address of the toy (skips the scan)")
    ap.add_argument("--auth-id", help="6-byte pairing ID as 12 hex characters")
    args = ap.parse_args()
    dp = Deadpool(args.address, bytes.fromhex(args.auth_id) if args.auth_id else None)
    try:
        await dp.connect()
        print("Ready. Type 'help' for commands.")
        loop = asyncio.get_running_loop()
        while True:
            line = (await loop.run_in_executor(None, sys.stdin.readline))
            if not line:
                break
            for part in line.strip().split(";"):
                if part.strip() and not await run_cmd(dp, part.strip()):
                    return
    finally:
        await dp.disconnect()
        print("Disconnected.")


if __name__ == "__main__":
    asyncio.run(main())
