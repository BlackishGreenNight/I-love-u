# mi-tv-mac

Diagnose a blank Xiaomi or Redmi TV connected to a Mac over HDMI. A single command checks the Mac display, the TV's LAN remote service and the MiLink port independently. You can then choose a recovery command.

[中文说明](README.zh-CN.md) · [MIT license](LICENSE)

## Start with a read-only check

Use Python 3.9 or later on macOS. There are no packages to install. From the directory containing `mi_tv.py`, run this to check just the Mac.

```sh
python3 mi_tv.py diagnose
```

To include the TV, replace `tv.example` with its Bonjour name or LAN IPv4 address. Use a TV you own or administer on a trusted local network.

```sh
export MI_TV_HOST=tv.example
python3 mi_tv.py diagnose
```

Example output from a Mac mini and a Redmi TV

```text
display   3840 x 2160, awake
remote    responding
milink    reachable
```

| Result | What it tells you | What to try next |
| --- | --- | --- |
| Display asleep | macOS has put the output to sleep | Run `caffeinate -d -u -t 30` and check again. |
| Display undetected | No exact match for the display name | Check the HDMI cable and use `--display-name "Mi TV"` with the name in System Information. |
| Remote responding | The status service replied on TCP 6095 | Check the picture separately. Some TVs keep this service running in standby. |
| MiLink reachable | TCP 6091 accepted a connection | If the cable is in HDMI 1, try `python3 mi_tv.py hdmi1`. |
| LAN services offline | Those two checks could not reach the TV | Confirm the address, network and power. A TV with power connected may still respond over HDMI-CEC. |

For automation, use `python3 mi_tv.py diagnose --json`. Each attempted check has an `ok` flag and a `detail` string. Without a host, only the display check is included. Exit codes are 0 for success, 1 for a failed command or check (including asleep), and 2 for invalid usage. No diagnostic command sends a key or changes the display mode.

## Send an explicit command

```sh
python3 mi_tv.py status --host tv.example
python3 mi_tv.py hdmi1 --host tv.example
python3 mi_tv.py volume-down --host tv.example
python3 mi_tv.py --help
```

`--host` overrides `MI_TV_HOST`. The MiLink commands `hdmi1`, `hdmi2` and `wake` check for both press and release receipts. A receipt alone cannot confirm the selected input or picture. Avoid repeated power toggles. The `power-button` command requires `--confirm-toggle` because it can turn a working TV off.

### Optional HDMI-CEC wake

Enable CEC control and automatic power-on in the TV settings. Use a CEC-capable Mac and HDMI connection, and install [MacTV](https://github.com/pengchujin/MacTV) separately. This project uses its [MacTVCEC command-line interface](https://github.com/pengchujin/MacTV/blob/b0d7db0b3b83454a1cf8e39d692a9a76f9024139/CLI/main.swift). No helper binary is bundled.

```sh
python3 mi_tv.py cec-wake
```

The default helper path is `/Applications/MacTV.app/Contents/MacOS/MacTVCEC`. If needed, set `MI_TV_CEC` or pass `--cec-tool` with the path to a trusted copy. The command requires exactly one CEC connection and works independently of LAN access. It sends Image View On, waits for the TV to report power on, wakes the Mac display for 30 seconds and requests the Mac input. It stops before changing inputs if the power report never arrives.

## Hardware coverage and contributions

This started as a tool for one Mac mini and one Redmi TV. The first public version was prepared in December 2026. The read-only checks were verified on that setup at 3840 × 2160. Earlier local tests confirmed CEC wake with automatic power-on enabled. Network wake timed out in standby on the same TV. Support varies by firmware, and a successful check cannot tell you what is visible on the panel.

Run the offline tests on any platform with Python 3.9+.

```sh
python3 -m unittest discover -s tests -v
```

If you test another model, [open a compatibility report](https://github.com/BlackishGreenNight/I-love-u/issues/new). Include the TV model, macOS version, connection type, command, redacted output and what appeared on screen. Remove personal names, addresses, serial numbers and network identifiers. For protocol changes, please add a test using synthetic responses.
