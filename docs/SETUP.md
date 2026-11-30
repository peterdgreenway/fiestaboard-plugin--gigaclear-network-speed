# Gigaclear network speed — Setup

Measures **download** and **upload** throughput in **Mbps**, plus **ping** and **jitter**, for a Vestaboard **Note** (15×3).

The test uses Cloudflare’s public speed endpoints from the FiestaBoard host (your Gigaclear line if that is the network path).

## Run test now

FiestaBoard has no custom dashboard buttons. To force a test immediately:

1. Open **Integrations → Gigaclear network speed**
2. Switch **Run test now** to **ON**
3. Click **Save Changes** — a full speed test runs at once (schedule is ignored)
4. Optionally switch **Run test now** back to **OFF** so only the daily window applies

## Test schedule

| Setting | Default | Meaning |
|---------|---------|---------|
| **Start time** | **08:15** | First test of the day (local time) |
| **End time** | **18:00** | No new tests after this time |
| **Interval** (`refresh_seconds`) | **3600** | Run every *n* seconds while inside the window |

Outside the window the plugin keeps the **last successful** result (or reports outside window if none yet).

Also set the FiestaBoard page/plugin refresh to the same interval so fetches occur on schedule.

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

Example (the figures are live results; both are rounded to integers):

```
GIGACLEAR SPEED
{67} DOWN   297mbs
{68} UP      16mbs
```

The download and upload figures are right-aligned to the same numeric column. The blue tile is fixed to DOWN and the violet tile is fixed to UP. Ping and jitter remain available as plugin variables, although they are no longer shown on the Note.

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
