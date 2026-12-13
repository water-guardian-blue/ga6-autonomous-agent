# GA6 Autonomous Chart Monitor

A continuously running worker for the TDS GA6 temporary chart question.

## What it does

- Runs continuously on Railway.
- Checks the authenticated GA6 question page every 30 seconds.
- Detects the temporary **Open your chart** link for `q-night-chart-server`.
- Reads chart data from Chart.js, Plotly, Highcharts or ECharts runtime data, with an SVG-tooltip fallback.
- Validates the assignment ID, contiguous date codes and whole-dollar revenue values.
- Publishes `report.json`, `README.md` and `extract.txt` in one Git commit.
- Submits a public permalink pinned to that commit SHA.

The worker fails closed: it does not publish or submit if values are missing, ambiguous or inconsistent.

## Security

- Browser state and GitHub credentials are runtime secrets, not repository files.
- Browser state is stored on a Railway persistent volume mounted at `/data`.
- The local bootstrap sends browser state only to the HTTPS Railway service.
- Never commit cookies, quiz URLs, `quizSign`, student email addresses, tokens or `.env` files.

## Required Railway settings

Mount a persistent volume at `/data`, then configure:

| Variable | Value |
|---|---|
| `BOOTSTRAP_TOKEN` | Random secret, at least 32 characters |
| `GITHUB_TOKEN` | Fine-grained PAT with Contents read/write for this repository only |
| `GITHUB_REPOSITORY` | `water-guardian-blue/ga6-autonomous-agent` |
| `GITHUB_BRANCH` | `main` |
| `POLL_SECONDS` | `30` |
| `DATA_DIR` | `/data` |

## Authenticate the exam browser once

On your Windows PC:

```powershell
py -m pip install playwright requests
py -m playwright install chromium
$env:WORKER_URL = "https://YOUR-RAILWAY-DOMAIN"
$env:BOOTSTRAP_TOKEN = "THE-BOOTSTRAP-TOKEN-YOU-SET-IN-RAILWAY"
py bootstrap_auth.py
```

A Chrome window opens. Sign in with your IITM account. The script waits until the page confirms the signed-in identity, then transfers the browser state to Railway over HTTPS. It does not write cookies to disk.

## Check status

- `GET /health`
- `GET /status`

The status endpoint never returns cookies, quiz URLs, `quizSign` values or credentials.

## Required output

The worker writes all three required files into one commit:

- `report.json` — assignment ID and date-to-revenue integer values.
- `README.md` — task and runtime documentation.
- `extract.txt` — reproducible extraction procedure.

The submitted URL is of the form:

`https://github.com/water-guardian-blue/ga6-autonomous-agent/blob/<commit-sha>/report.json`

## Important limitations

The chart has not yet been available during setup, so the extraction logic has not been validated against the live chart. The worker reports a processing failure rather than guessing if the chart uses an unsupported structure. Check `/status` and Railway logs after deployment.