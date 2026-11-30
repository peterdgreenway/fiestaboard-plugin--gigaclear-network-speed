# FiestaBoard plugin: Gigaclear network speed

Vestaboard **Note** (15×3) plugin that measures line speed in **Mbps**. Version 1.4.10 displays a fixed title and independently colour-coded DOWN/UP lines, with rounded integer speeds aligned in the same column.

- Shows a temporary **GIGACLEAR SPEED / TESTING IN / PROGRESS ...** Note while measurements run in the background, then replaces it with the completed readings
- Download & upload throughput
- Ping and jitter
- Minimum/maximum sample speeds for diagnosing inconsistent results
- Parallel HTTP connections per sample (automatically increased when needed to keep each request at or below 8 MB), with three independent samples per direction; the **median aggregate throughput** is displayed
- Configurable payloads (default **50 MB** per sample in each direction); 50 MB samples automatically use at least seven connections
- Configurable rated service speed (default **250 Mbps**) and tolerance (default **±15%**; green band **212.5–287.5 Mbps**)
- Test window **08:15–18:00** (local), every *n* seconds
- A **90-second overall deadline** publishes a red FAILED status instead of leaving the board in TESTING indefinitely; individual HTTP requests use a 20-second inactivity timeout (configurable 10–30 seconds)
- Author: **peterdgreenway**

## Note layout

```
{{gigaclear_network_speed.note_row1}}
{{gigaclear_network_speed.note_row2}}
{{gigaclear_network_speed.note_row3}}
```

## Install

```bash
curl -X POST http://localhost:4420/api/plugins/install \
  -H "Content-Type: application/json" \
  -d '{"repository": "https://github.com/peterdgreenway/fiestaboard-plugin--gigaclear-network-speed"}'
```

Repo: https://github.com/peterdgreenway/fiestaboard-plugin--gigaclear-network-speed

## Licence

MIT
