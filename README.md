# FiestaBoard plugin: Gigaclear network speed

Vestaboard **Note** (15×3) plugin that measures line speed in **Mbps**. Version 1.4.0 displays a fixed title, blue DOWN line and violet UP line, with rounded integer speeds aligned in the same column.

- Download & upload throughput
- Ping and jitter
- Minimum/maximum sample speeds for diagnosing inconsistent results
- Four parallel HTTP connections per sample, with three independent samples per direction; the **median aggregate throughput** is displayed
- Configurable payloads (default **50 MB** per sample in each direction)
- Test window **08:15–18:00** (local), every *n* seconds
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
