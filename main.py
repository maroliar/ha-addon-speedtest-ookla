"""Speedtest (Ookla) add-on: runs the official CLI on a schedule and publishes it through MQTT discovery."""
from __future__ import annotations

import json
import sys
import threading
from datetime import datetime, timedelta

import paho.mqtt.client as mqtt

import ookla

ADDON_VERSION = "0.1.0"
OPTIONS_PATH = "/data/options.json"
DISCOVERY_PREFIX = "homeassistant"
BASE = "speedtest_ookla"
STATE_TOPIC = f"{BASE}/state"
ATTRS_TOPIC = f"{BASE}/attributes"
AVAILABILITY_TOPIC = f"{BASE}/availability"
RUN_TOPIC = f"{BASE}/run/set"

ORIGIN = {
    "name": "Speedtest (Ookla) add-on",
    "sw_version": ADDON_VERSION,
    "support_url": "https://github.com/maroliar/ha-addon-speedtest-ookla",
}
DEVICE = {
    "identifiers": ["speedtest_ookla_addon"],
    "name": "Speedtest (Ookla)",
    "manufacturer": "Ookla",
    "model": "Speedtest CLI",
    "configuration_url": "https://www.speedtest.net",
}


def log(msg: str) -> None:
    print(f"[{datetime.now().strftime('%d/%m/%Y - %H:%M:%S')}] {msg}", flush=True)


def entity_configs() -> list[tuple[str, str, dict]]:
    """(component, object_id, config) for every entity the add-on exposes."""
    common = {"device": DEVICE, "origin": ORIGIN, "availability_topic": AVAILABILITY_TOPIC}

    def sensor(key, name, **extra):
        return ("sensor", f"{BASE}_{key}", {
            "name": name, "unique_id": f"{BASE}_{key}", "default_entity_id": f"sensor.{BASE}_{key}",
            "state_topic": STATE_TOPIC, "value_template": f"{{{{ value_json.get('{key}') }}}}",
            **common, **extra})

    speed = {"device_class": "data_rate", "unit_of_measurement": "Mbit/s",
             "state_class": "measurement", "suggested_display_precision": 0}
    ms = {"device_class": "duration", "unit_of_measurement": "ms",
          "state_class": "measurement", "suggested_display_precision": 0}
    return [
        sensor("download", "Download", icon="mdi:download", json_attributes_topic=ATTRS_TOPIC, **speed),
        sensor("upload", "Upload", icon="mdi:upload", **speed),
        sensor("ping", "Ping", icon="mdi:timer-outline", **ms),
        sensor("jitter", "Jitter", icon="mdi:sine-wave", entity_category="diagnostic", **ms),
        sensor("packet_loss", "Packet loss", icon="mdi:package-variant-remove", unit_of_measurement="%",
               state_class="measurement", entity_category="diagnostic"),
        sensor("server", "Server", icon="mdi:server-network"),
        sensor("isp", "Provider", icon="mdi:web"),
        sensor("last_test", "Last test", device_class="timestamp"),
        sensor("status", "Last test status", icon="mdi:check-network-outline", entity_category="diagnostic"),
        ("button", f"{BASE}_run", {
            "name": "Run now", "unique_id": f"{BASE}_run", "default_entity_id": f"button.{BASE}_run",
            "icon": "mdi:speedometer", "command_topic": RUN_TOPIC, **common}),
    ]


def next_slot(now: datetime, interval_min: int, offset_min: int) -> datetime:
    """Next run time on a fixed grid: offset, offset+interval, ... counted from midnight.

    With the defaults (60, 5) that is every hour at :05, so a restart of HA or of the
    add-on never triggers a test by itself.
    """
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    t = midnight + timedelta(minutes=offset_min)
    while t <= now:
        t += timedelta(minutes=interval_min)
    if t.date() != now.date():  # the grid restarts every midnight
        t = min(t, midnight + timedelta(days=1, minutes=offset_min))
    return t


class Addon:
    def __init__(self, options: dict):
        self.servers = [int(s) for s in options.get("servers") or []]
        self.interval_min = options.get("interval_minutes", 60)
        self.offset_min = options.get("offset_minutes", 5)
        self.mqtt_cfg = options["mqtt"]
        self.run_lock = threading.Lock()  # never two tests at the same time
        self.wake = threading.Event()     # set by the "Run now" button
        self.last_state: dict | None = None
        self.last_attrs: dict | None = None
        self.mqtt = self._connect_mqtt()

    # ---- MQTT -------------------------------------------------------------------------------
    def _connect_mqtt(self) -> mqtt.Client:
        c = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2, client_id="speedtest_ookla_addon")
        if self.mqtt_cfg.get("user"):
            c.username_pw_set(self.mqtt_cfg["user"], self.mqtt_cfg.get("pass", ""))
        c.will_set(AVAILABILITY_TOPIC, "offline", qos=1, retain=True)
        c.on_connect = self._on_connect
        c.on_message = self._on_message
        c.reconnect_delay_set(min_delay=5, max_delay=120)
        c.connect_async(self.mqtt_cfg["host"], self.mqtt_cfg["port"])
        c.loop_start()
        return c

    def _on_connect(self, client, userdata, flags, reason_code, properties):
        if reason_code.is_failure:
            log(f"MQTT connection failed: {reason_code}")
            return
        log("Connected to MQTT broker.")
        client.subscribe(RUN_TOPIC, qos=1)
        client.subscribe(f"{DISCOVERY_PREFIX}/status", qos=1)  # HA restarted -> resend discovery
        # the retained result of the previous run, so a failed first test doesn't wipe the numbers
        client.subscribe([(STATE_TOPIC, 1), (ATTRS_TOPIC, 1)])
        self._publish_all()

    def _on_message(self, client, userdata, msg):
        if msg.topic == RUN_TOPIC:
            log("Test requested from Home Assistant.")
            self.wake.set()
        elif msg.topic in (STATE_TOPIC, ATTRS_TOPIC):
            self._restore(msg.topic, msg.payload)
        elif msg.topic.endswith("/status") and msg.payload == b"online":
            self._publish_all()

    def _restore(self, topic: str, payload: bytes) -> None:
        """Adopt a retained state/attributes message, only while nothing newer is known."""
        try:
            data = json.loads(payload)
        except ValueError:
            return
        if not isinstance(data, dict):
            return
        if topic == STATE_TOPIC and self.last_state is None:
            self.last_state = data
            log(f"Restored last result from MQTT (test of {data.get('last_test')}).")
        elif topic == ATTRS_TOPIC and self.last_attrs is None:
            self.last_attrs = data

    def _send(self, topic: str, payload: str) -> None:
        self.mqtt.publish(topic, payload, qos=1, retain=True)

    def _publish_all(self) -> None:
        for component, object_id, cfg in entity_configs():
            self._send(f"{DISCOVERY_PREFIX}/{component}/{object_id}/config", json.dumps(cfg))
        if self.last_state is not None:
            self._send(STATE_TOPIC, json.dumps(self.last_state))
        if self.last_attrs is not None:
            self._send(ATTRS_TOPIC, json.dumps(self.last_attrs))
        self._send(AVAILABILITY_TOPIC, "online")

    # ---- test --------------------------------------------------------------------------------
    def run_test(self) -> None:
        if not self.run_lock.acquire(blocking=False):
            log("A test is already running; ignoring.")
            return
        try:
            log(f"Running speedtest (servers in order: {self.servers})...")
            try:
                r = ookla.run_first_working(self.servers, log=log)
            except ookla.SpeedtestError as e:
                log(f"TEST FAILED: {e}")
                # keep the last good numbers, only flag the failure
                state = dict(self.last_state or {})
                state["status"] = f"error: {str(e)[:200]}"
                self.last_state = state
                self._send(STATE_TOPIC, json.dumps(state))
                return
            now = datetime.now().astimezone().isoformat(timespec="seconds")
            self.last_state = {
                "download": r.download_mbps, "upload": r.upload_mbps, "ping": r.ping_ms,
                "jitter": r.jitter_ms, "packet_loss": r.packet_loss_pct,
                "server": r.server_name, "isp": r.isp, "last_test": now, "status": "ok",
            }
            self.last_attrs = {"server_id": r.server_id, "result_url": r.result_url,
                               "ookla_timestamp": r.timestamp, **r.extra}
            self._send(STATE_TOPIC, json.dumps(self.last_state))
            self._send(ATTRS_TOPIC, json.dumps(self.last_attrs))
            log(f"OK - {r.download_mbps} / {r.upload_mbps} Mbit/s, ping {r.ping_ms} ms - "
                f"{r.server_name} (id {r.server_id}) - {r.isp}")
        finally:
            self.run_lock.release()

    def run(self) -> None:
        while True:
            nxt = next_slot(datetime.now(), self.interval_min, self.offset_min)
            log(f"Next scheduled test: {nxt.strftime('%d/%m %H:%M')}.")
            self.wake.wait(timeout=max(0.0, (nxt - datetime.now()).total_seconds()))
            self.run_test()
            self.wake.clear()  # presses made while a test was running are dropped


def main() -> None:
    with open(OPTIONS_PATH, encoding="utf-8") as f:
        options = json.load(f)
    if not options.get("servers"):
        log("ERROR: no servers configured (add-on Configuration tab).")
        sys.exit(1)
    if not options.get("mqtt", {}).get("host"):
        log("ERROR: mqtt.host not configured (add-on Configuration tab).")
        sys.exit(1)
    addon = Addon(options)
    log(f"Add-on {ADDON_VERSION} started. Servers: {addon.servers} - every {addon.interval_min} min "
        f"(offset {addon.offset_min} min).")
    addon.run()


if __name__ == "__main__":
    main()
