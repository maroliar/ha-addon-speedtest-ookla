# Changelog

## 0.1.0 (2026-12-02)
- First version: official Ookla CLI 1.2.0 (pinned SHA-256), fixed server list with fallback, fixed hourly grid
  (no test on start), "Run now" button, MQTT discovery with availability and retained results.
- On start, the last retained result is read back from MQTT, so a failed first test keeps the previous numbers.
