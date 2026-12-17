# Adventurer 5M protocol notes

What this app uses, learned from [UshMask/flashforge-device-tab](https://github.com/UshMask/flashforge-device-tab)
and checked against a real Adventurer 5M running firmware v5.2.0.

## TCP 8899 (no login)

Line based, each command starts with `~` and ends with `\r\n`. Every reply ends with `\r\nok\r\n`.
Open a session with `~M601 S1` and release it with `~M602`. (`~M601` may answer "Control failed" when something
else holds the session; read commands still answer.)

| Command | Gives |
|---|---|
| `~M115` | Machine type, name, firmware, serial number, MAC |
| `~M105` | `T0:32.0/0.0 T1:0.0/0.0 B:34.0/0.0` (actual/target) |
| `~M119` | `MachineStatus` (`READY`, `BUILDING_FROM_SD`, `PAUSED`, ...), `LED`, `CurrentFile` |
| `~M27` | `SD printing byte 42/100` (a percentage) and `Layer: 10/200` |

## HTTP 8898 (needs serial number and CheckCode)

`POST` with a JSON body `{"serialNumber": "...", "checkCode": "...", ...}`. Answers `{"code": 0, ...}`; `code: 1`
means wrong serial ("SN is different") or wrong CheckCode ("Access code is different"), and `-2` means LAN mode is off.

| Path | Body extra | Gives / does |
|---|---|---|
| `/detail` | | Status, temperatures, `printProgress` (0 to 1), `printFileName`, layers, `estimatedTime`, `printDuration`, fans, `lightStatus`, `cameraStreamUrl` |
| `/control` | `{"payload": {"cmd": "jobCtl_cmd", "args": {"jobID": "", "action": "pause"}}}` | `action` is `pause`, `continue` or `cancel` |
| `/control` | `{"payload": {"cmd": "lightControl_cmd", "args": {"status": "open"}}}` | `open` or `close` |

## Camera, HTTP 8080

`GET /?action=stream` returns an MJPEG stream (`multipart/x-mixed-replace`). The printer handles few simultaneous
viewers, so the app opens one upstream connection and fans the frames out to every browser. It closes the stream a
few seconds after the last viewer leaves. The stream is only served while the printer's camera is active.

## UDP discovery

Send any datagram (one zero byte works) to multicast `225.0.0.9:19000` or broadcast port `48899`. Each printer
answers from its own address with 320 bytes (checked on firmware 5.2.0; `discovery.py` decodes it):

| Offset | Size | Content |
|---|---|---|
| 0 | 128 | Machine name, NUL padded (defaults to the serial number) |
| 132 | 2 | TCP control port, big endian (8899) |
| 142 | 2 | HTTP API port, big endian (8898) |
| 146 | 128 | Serial number, NUL padded |
| 280 | 16 | Firmware version, NUL padded |

The other bytes are constant on our printer and not decoded.
