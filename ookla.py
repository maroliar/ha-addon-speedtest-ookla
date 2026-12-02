"""Runs the official Ookla Speedtest CLI and turns its JSON answer into plain values."""
from __future__ import annotations

import json
import subprocess
from dataclasses import dataclass, field

CLI = "speedtest"
TIMEOUT_S = 150  # a full test takes ~20-40 s; this only catches a hung CLI


class SpeedtestError(Exception):
    pass


@dataclass
class Result:
    download_mbps: float
    upload_mbps: float
    ping_ms: float
    jitter_ms: float | None
    packet_loss_pct: float | None
    isp: str | None
    server_id: int | None
    server_name: str
    timestamp: str | None
    result_url: str | None
    extra: dict = field(default_factory=dict)


def _mbps(section: dict) -> float:
    # The CLI reports bandwidth in bytes per second.
    return round(section["bandwidth"] * 8 / 1_000_000, 2)


def parse_result(raw: dict) -> Result:
    """Parse the CLI's `-f json` result object."""
    if raw.get("type") != "result":
        raise SpeedtestError(f"unexpected answer type: {raw.get('type')!r}")
    server = raw.get("server") or {}
    ping = raw.get("ping") or {}
    name = " - ".join(p for p in (server.get("name"), server.get("location")) if p) or "?"
    loss = raw.get("packetLoss")
    return Result(
        download_mbps=_mbps(raw["download"]),
        upload_mbps=_mbps(raw["upload"]),
        ping_ms=round(float(ping["latency"]), 1),
        jitter_ms=round(float(ping["jitter"]), 1) if ping.get("jitter") is not None else None,
        packet_loss_pct=round(float(loss), 1) if loss is not None else None,
        isp=raw.get("isp"),
        server_id=server.get("id"),
        server_name=name,
        timestamp=raw.get("timestamp"),
        result_url=(raw.get("result") or {}).get("url"),
        extra={
            "server_host": server.get("host"),
            "server_country": server.get("country"),
            "download_latency_ms": (raw["download"].get("latency") or {}).get("iqm"),
            "upload_latency_ms": (raw["upload"].get("latency") or {}).get("iqm"),
        },
    )


def _error_from(stdout: str, stderr: str, code: int) -> str:
    """The CLI writes errors as JSON log lines; keep the most useful message."""
    for line in (stderr + "\n" + stdout).splitlines():
        try:
            obj = json.loads(line)
        except ValueError:
            continue
        if obj.get("level") == "error" or obj.get("type") == "log":
            return obj.get("message", line)
    text = (stderr or stdout).strip()
    return text[-300:] if text else f"exit code {code}"


def run(server_id: int) -> Result:
    cmd = [CLI, "--accept-license", "--accept-gdpr", "--format=json", f"--server-id={server_id}"]
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=TIMEOUT_S)
    except subprocess.TimeoutExpired as e:
        raise SpeedtestError(f"server {server_id}: no answer in {TIMEOUT_S} s") from e
    if p.returncode != 0:
        raise SpeedtestError(f"server {server_id}: {_error_from(p.stdout, p.stderr, p.returncode)}")
    for line in reversed(p.stdout.splitlines()):
        try:
            raw = json.loads(line)
        except ValueError:
            continue
        if raw.get("type") == "result":
            return parse_result(raw)
    raise SpeedtestError(f"server {server_id}: no result in the CLI output")


def run_first_working(server_ids: list[int], log=print) -> Result:
    """Try each configured server in order; the first one that answers wins."""
    errors = []
    for sid in server_ids:
        try:
            return run(sid)
        except SpeedtestError as e:
            log(f"Server {sid} failed: {e}")
            errors.append(str(e))
    raise SpeedtestError("all servers failed: " + " | ".join(errors))
