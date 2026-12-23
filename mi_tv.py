#!/usr/bin/env python3
"""Diagnose a Mi TV connected to a Mac. Only explicit commands send keys."""

import argparse
import ctypes
import http.client
import json
import os
from pathlib import Path
import socket
import struct
import subprocess
import sys
import time
from urllib.parse import urlencode


KEYS = {
    "up": "up", "down": "down", "left": "left", "right": "right",
    "ok": "enter", "back": "back", "home": "home", "menu": "menu",
    "volume-up": "volumeup", "volume-down": "volumedown",
    "power-button": "power",
}
MILINK_KEYS = {"hdmi1": 243, "hdmi2": 244, "wake": 224}
DEFAULT_CEC = "/Applications/MacTV.app/Contents/MacOS/MacTVCEC"
TIMEOUT = 3
CHECK_ERRORS = (OSError, ValueError, subprocess.SubprocessError, http.client.HTTPException)


def remote(address, path, **params):
    """Ask the local remote service. Do not print user-defined device names."""
    connection = http.client.HTTPConnection(address, 6095, timeout=TIMEOUT)
    try:
        connection.request("GET", f"/{path}?{urlencode(params)}")
        response = connection.getresponse()
        if response.status != 200:
            raise ValueError(f"HTTP {response.status}")
        body = response.read(8193)
        if len(body) > 8192:
            raise ValueError("Remote reply too large")
        result = json.loads(body)
    finally:
        connection.close()
    status = result.get("status") if isinstance(result, dict) else None
    if type(status) is not int or status != 0:
        raise ValueError("No success response from the TV")


def key_frame(keycode, action):
    # Each field is a tag followed by a signed integer. The TV fills in zero times.
    fields = {1: 0, 2: action, 3: keycode, 4: 0, 5: 0, 6: 0,
              7: 0, 8: 0, 10: -1, 11: 0x101}
    data = b"".join(struct.pack("!Bq" if tag in (7, 8) else "!Bi", tag, value)
                    for tag, value in fields.items())
    payload = struct.pack("!BIH", 1, action + 1, len(data)) + data
    return struct.pack("!BH", 4, len(payload)) + payload


def read_acks(stream):
    """Expect distinct press and release replies, possibly out of order."""
    pending = {1, 2}
    for _ in range(8):
        header = stream.read(3)
        if len(header) != 3:
            break
        frame_type, length = struct.unpack("!BH", header)
        reply = stream.read(length)
        if len(reply) != length:
            break
        if frame_type == 4 and length >= 7 and reply[0] == 2:
            pending.discard(struct.unpack("!I", reply[1:5])[0])
            if not pending:
                return
    raise ValueError("Incomplete MiLink key acknowledgement")


def send_milink_key(address, keycode):
    with socket.create_connection((address, 6091), timeout=TIMEOUT) as connection:
        connection.sendall(key_frame(keycode, 0))
        time.sleep(0.06)
        connection.sendall(key_frame(keycode, 1))
        with connection.makefile("rb") as stream:
            read_acks(stream)


def display_asleep(display_id):
    core = ctypes.CDLL("/System/Library/Frameworks/CoreGraphics.framework/CoreGraphics")
    sleeping = core.CGDisplayIsAsleep
    sleeping.argtypes = [ctypes.c_uint32]
    sleeping.restype = ctypes.c_uint32
    return bool(sleeping(display_id))


def mac_display(name):
    report = json.loads(subprocess.check_output(
        ["/usr/sbin/system_profiler", "SPDisplaysDataType", "-json", "-detailLevel", "mini"],
        timeout=8,
    ))
    if not isinstance(report, dict) or not isinstance(report.get("SPDisplaysDataType"), list):
        raise ValueError("Unexpected display report")
    matches = []
    for card in report["SPDisplaysDataType"]:
        if not isinstance(card, dict):
            continue
        displays = card.get("spdisplays_ndrvs") or []
        if isinstance(displays, list):
            matches.extend(d for d in displays if isinstance(d, dict) and d.get("_name") == name)
    if not matches:
        return "not detected", False
    if len(matches) > 1:
        return "more than one display with that name", False
    display = matches[0]
    if display.get("spdisplays_online") != "spdisplays_yes":
        return "offline", False
    number = display.get("_spdisplays_displayID")
    if not str(number).isdecimal():
        return "online, sleep state unknown", False
    asleep = display_asleep(int(number))
    resolution = display.get("_spdisplays_pixels", "resolution unknown")
    return f"{resolution}, {'asleep' if asleep else 'awake'}", not asleep


def check_remote(address):
    remote(address, "request", action="isalive")
    return "responding", True


def check_milink(address):
    with socket.create_connection((address, 6091), timeout=TIMEOUT):
        return "reachable", True


def diagnose(host, display_name):
    """Attempt all checks even if one interface is offline."""
    checks = {"display": (mac_display, display_name)}
    results = {}
    if host:
        try:
            # Resolve once so both LAN checks use the same IPv4 endpoint.
            address = socket.gethostbyname(host)
        except OSError:
            for name in ("remote", "milink"):
                results[name] = {"ok": False, "detail": "Cannot resolve TV hostname"}
        else:
            checks.update({"remote": (check_remote, address), "milink": (check_milink, address)})
    for name, (probe, target) in checks.items():
        try:
            detail, ok = probe(target)
        except CHECK_ERRORS as error:
            detail, ok = str(error) or type(error).__name__, False
        results[name] = {"ok": ok, "detail": detail}
    return results


def cec(tool, action, connection=None):
    args = [str(Path(tool).expanduser().resolve()), action]
    if connection is not None:
        args.extend([str(connection), "0"])
    result = subprocess.run(args, capture_output=True, text=True, timeout=7)
    if result.returncode:
        raise ValueError(result.stderr.strip() or f"CEC {action} failed")
    reply = json.loads(result.stdout)
    if not isinstance(reply, dict):
        raise ValueError("Unexpected MacTVCEC response")
    return reply


def cec_wake(tool):
    links = cec(tool, "connections").get("connections")
    if not isinstance(links, list) or len(links) != 1:
        raise ValueError("Exactly one HDMI-CEC connection is required")
    if not isinstance(links[0], dict) or not str(links[0].get("id")).isdigit():
        raise ValueError("Missing CEC connection ID")
    link = links[0]["id"]
    cec(tool, "viewOn", link)
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        try:
            raw = cec(tool, "powerStatus", link).get("raw")
            if isinstance(raw, list) and raw[1:3] == [0x90, 0]:
                break
        except (ValueError, subprocess.TimeoutExpired):
            # A TV can be unresponsive while booting.
            pass
        time.sleep(2)
    else:
        raise ValueError("No CEC power-on report. Mac input was not requested")
    subprocess.Popen(
        ["/usr/bin/caffeinate", "-d", "-u", "-t", "30"],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        start_new_session=True,
    )
    time.sleep(1)
    cec(tool, "macInput", link)
    print("TV reported power on. Requested Mac input. Check the picture on the TV.")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=("diagnose", "status", "cec-wake", *MILINK_KEYS, *KEYS))
    parser.add_argument("--host", default=os.getenv("MI_TV_HOST"),
                        help="TV hostname or IPv4 address on your LAN (or MI_TV_HOST)")
    parser.add_argument("--display-name", default="Mi TV", help="exact macOS display name")
    parser.add_argument("--cec-tool", default=os.getenv("MI_TV_CEC", DEFAULT_CEC),
                        help="path to the optional MacTVCEC executable")
    parser.add_argument("--json", action="store_true", help="machine-readable diagnose output")
    parser.add_argument("--confirm-toggle", action="store_true",
                        help="allow the power-button command to toggle power")
    args = parser.parse_args(argv)
    cmd = args.command
    if args.json and cmd != "diagnose":
        parser.error("--json requires diagnose")
    if cmd == "power-button" and not args.confirm_toggle:
        parser.error("power-button can turn the TV off. Add --confirm-toggle to proceed")
    if cmd not in ("diagnose", "cec-wake") and not args.host:
        parser.error("provide --host or set MI_TV_HOST")
    try:
        if cmd == "diagnose":
            checks = diagnose(args.host, args.display_name)
            if args.json:
                print(json.dumps(checks, ensure_ascii=False))
            else:
                for name, result in checks.items():
                    print(f"{name:8}  {result['detail']}")
                if not args.host:
                    print("LAN checks skipped. Provide --host to include them.")
            return 0 if all(check["ok"] for check in checks.values()) else 1
        if cmd == "cec-wake":
            cec_wake(args.cec_tool)
            return 0
        address = socket.gethostbyname(args.host)
        if cmd == "status":
            check_remote(address)
            print("TV remote service is responding.")
            return 0
        if cmd in MILINK_KEYS:
            send_milink_key(address, MILINK_KEYS[cmd])
        else:
            remote(address, "controller", action="keyevent", keycode=KEYS[cmd])
        print(f"TV acknowledged {cmd}. Check the result on the TV.")
        return 0
    except CHECK_ERRORS as error:
        print(f"{cmd} failed: {error}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
