# Gigaclear network speed — Setup

Measures **download** and **upload** throughput in **Mbps**, plus **ping** and **jitter**, for a Vestaboard **Note** (15×3).

When a test starts, the Note immediately displays **GIGACLEAR SPEED / TESTING IN / PROGRESS ...**. Measurements run in a background worker so the board render is not blocked; the next render tick replaces the status with the completed speed readings. The plugin retains its configured test interval and only starts a new measurement when due.

The test uses Cloudflare’s public speed endpoints from the FiestaBoard host (your Gigaclear line if that is the network path). Each sample uses parallel HTTP connections to better saturate the line. The plugin automatically increases the effective connection count when necessary to keep each individual HTTP request at or below **8 MB**. This avoids the HTTP 403 response observed with larger Cloudflare requests. Each direction runs three independent samples and reports the **median** aggregate speed. This reduces the effect of a single unusually slow or fast request and avoids relying on one TCP stream. The minimum and maximum sample speeds are also exposed as diagnostic variables.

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

The plugin uses FiestaBoard's live render ticks to change the Note from the temporary testing message to the completed readings. The configured interval above still controls how often a new speed test starts.

## Enable

1. **Integrations** → **Gigaclear network speed**
2. Set **Download payload (MB)** — default **50 MB per sample**
3. Set **Upload payload (MB)** — recommended **50 MB per sample** for your symmetric 250 Mbps service
4. Set **Samples per direction** — default **3** (keep this at 3 for a good balance of consistency and data use)
5. Set **Parallel connections** — default **4** (minimum concurrent connections within each sample; the plugin automatically adds connections when required by the 8 MB per-request safety limit)
6. Optionally adjust timeouts and whether to run up/down
7. **Save Changes** (re-runs the test)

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
| **Download payload (MB)** | **50** | Each independent download sample |
| **Upload payload (MB)** | **50** | Each independent upload sample |
| **Samples per direction** | **3** | Number of independent tests; median speed is displayed |
| **Parallel connections** | **4** | Minimum concurrent HTTP transfers; automatically increased to keep each individual request at or below 8 MB. A 50 MB sample uses at least 7 connections. |

Larger payloads better reflect sustained line rate; they take longer and use more bandwidth. With the recommended 50 MB × 3 samples in each direction, each complete test transfers approximately 300 MB in total. At an hourly schedule this is roughly 3 GB over a ten-test day. If upgrading from v1.3.0, check both saved payload settings: FiestaBoard may retain the old **30 MB download** and **10 MB upload** values. Change both **Download payload (MB)** and **Upload payload (MB)** to **50 MB** to use the new recommended sample size.

## Variables

| Variable | Description |
|----------|-------------|
| `download_mbps` | Download speed (Mbps, 2 dp) |
| `upload_mbps` | Upload speed (Mbps, 2 dp) |
| `download_mbps_int` / `upload_mbps_int` | Rounded integers |
| `ping_ms` / `jitter_ms` | Latency metrics |
| `payload_mb` | Configured download payload |
| `download_bytes` / `upload_bytes` | Bytes transferred |
| `download_seconds` / `upload_seconds` | Combined duration across samples |
| `sample_count` | Number of samples used per direction |
| `parallel_connections` | Effective number of concurrent HTTP connections per sample after automatic size-based scaling |
| `download_mbps_min` / `download_mbps_max` | Slowest/fastest download sample |
| `upload_mbps_min` / `upload_mbps_max` | Slowest/fastest upload sample |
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
