# Gigaclear network speed — Setup

Measures **download** and **upload** throughput in **Mbps**, plus **ping** and **jitter**, for a Vestaboard **Note** (15×3).

The test uses Cloudflare’s public speed endpoints from the FiestaBoard host (your Gigaclear line if that is the network path).

## Enable

1. **Integrations** → **Gigaclear network speed**
2. Set **Download payload (MB)** — default **30**
3. Optionally adjust upload payload, timeouts, and whether to run up/down
4. **Save Changes** (re-runs the test)

No API key required.

## Note page

```
{{gigaclear_network_speed.note_row1}}
{{gigaclear_network_speed.note_row2}}
{{gigaclear_network_speed.note_row3}}
```

Example:

```
{66} D 940 Mbps
{63} U 110 Mbps
12ms 30MB
```

## Payload size

| Setting | Default | Meaning |
|---------|---------|---------|
| **Download payload (MB)** | **30** | Bytes downloaded to compute download Mbps |
| **Upload payload (MB)** | **10** | Bytes uploaded to compute upload Mbps |

Larger payloads better reflect sustained line rate; they take longer and use more bandwidth.

## Variables

| Variable | Description |
|----------|-------------|
| `download_mbps` | Download speed (Mbps, 2 dp) |
| `upload_mbps` | Upload speed (Mbps, 2 dp) |
| `download_mbps_int` / `upload_mbps_int` | Rounded integers |
| `ping_ms` / `jitter_ms` | Latency metrics |
| `payload_mb` | Configured download payload |
| `download_bytes` / `upload_bytes` | Bytes transferred |
| `download_seconds` / `upload_seconds` | Duration of each leg |
| `quality` | EXCELLENT / GOOD / OK / SLOW / FAIL |
| `download_colour` / `upload_colour` | Colour tile codes |
| `isp_label` | Gigaclear |
| `test_server` | Cloudflare |
| `summary` | Short one-line summary |

## Install

```bash
curl -X POST http://localhost:4420/api/plugins/install \
  -H "Content-Type: application/json" \
  -d '{"repository": "https://github.com/peterdgreenway/fiestaboard-plugin--gigaclear-network-speed"}'
```

Plugin id: `gigaclear_network_speed`
