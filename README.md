# Speedtest (Ookla) - Home Assistant add-on

Runs the **official Ookla Speedtest CLI** on a schedule, against **servers you choose by ID**, and publishes
the result to Home Assistant through **MQTT discovery**: no YAML, the entities appear under one *Speedtest (Ookla)* device.

## Why

The built-in `speedtestdotnet` integration uses `speedtest-cli`, a library that has been archived since 2024 (last release
in 2021). It finds servers through legacy endpoints that often return a list from the wrong country, so you can't pick a
local server and results swing from 900 to 8 Mbit/s. It also sometimes reports a 1,800,000 ms ping, and it runs a test
on every HA restart. See home-assistant/core issues #179173, #195372 and #177291, and PR #193689, which proposes
replacing the library.

This add-on avoids all of that:
- it uses Ookla's own CLI;
- it always tests against the servers in your list (the first one that answers);
- it runs on a fixed clock grid (by default every hour at :05), never just because HA or the add-on started.

The test goes out through whatever internet link the router is using at that moment, so on a dual-WAN setup it measures
the active link. The **Provider** sensor shows which one it was.

## Entities

| entity | what it is |
|---|---|
| `sensor.speedtest_ookla_download` / `_upload` | Mbit/s. Download carries attributes: server id/host/country, result URL, loaded latency |
| `sensor.speedtest_ookla_ping` | idle latency, ms |
| `sensor.speedtest_ookla_jitter` / `_packet_loss` | diagnostic. Packet loss stays *unknown* when the CLI doesn't report it, which is common |
| `sensor.speedtest_ookla_server` | server used, e.g. `eir - Dublin` |
| `sensor.speedtest_ookla_isp` | provider seen by Ookla (shows which WAN link was used) |
| `sensor.speedtest_ookla_last_test` | timestamp of the last successful test |
| `sensor.speedtest_ookla_status` | `ok`, or `error: …` when the last attempt failed (the numbers keep the last good test) |
| `button.speedtest_ookla_run` | runs a test now |

States are retained in MQTT, so the last result survives an HA restart. All entities go **unavailable** if the add-on stops.

## Installation (local add-on)

1. Copy this folder to `/addons/ha-addon-speedtest-ookla` on the Home Assistant host (Samba or SSH add-on).
2. **Settings → Add-ons → Add-on store → ⋮ → Check for updates**; *Speedtest (Ookla)* appears under *Local add-ons*.
3. Install it, set your MQTT broker in the **Configuration** tab and start it. The first test runs at the next slot of the
   grid; press **Run now** if you don't want to wait.

## Configuration

| option | default | notes |
|---|---|---|
| `servers` | `58482, 35422, 55324` | Ookla server IDs, tried in order. Defaults: eir, fdcservers.net and WARIAN, all in Dublin. Find IDs near you at `https://www.speedtest.net/api/js/servers?engine=js&search=<your city>` |
| `interval_minutes` | `60` | 15-1440 |
| `offset_minutes` | `5` | minute of the grid, counted from midnight: with 60/5 the tests run at 00:05, 01:05… |
| `mqtt.host` / `port` / `user` / `pass` | `core-mosquitto`, 1883 | your MQTT broker |

## Notes

- **Ookla licence:** the CLI is free for personal, non-commercial use. The add-on starts it with `--accept-license
  --accept-gdpr`, so by installing it you accept Ookla's EULA, terms and privacy policy
  (https://www.speedtest.net/about/eula). Ookla keeps the results, as it does on its website.
- **Data use:** a gigabit test moves about 1.5 GB. Keep the interval in mind if the active link is a metered 4G backup.
- The CLI binary (1.2.0) is downloaded from `install.speedtest.net` at build time and checked against a pinned SHA-256.

## Development

```
python -m unittest discover -s tests
```
The test fixture follows the CLI's `--format=json` result, with documentation addresses (RFC 5737) and a zero result ID.

## AI disclosure

This add-on was written with [Claude Code](https://claude.com/claude-code). I set the requirements, made the design
decisions, and tested it on my own Home Assistant, and I'm responsible for what's here. Claude wrote most of the code and
the docs. Commits carry a `Co-Authored-By: Claude` trailer.
