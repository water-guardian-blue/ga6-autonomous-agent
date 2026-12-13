import asyncio
import hashlib
import hmac
import json
import logging
import math
import os
import re
import time
from pathlib import Path
from typing import Any

import requests
from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel
from playwright.async_api import async_playwright, BrowserContext, Page

logging.basicConfig(level=os.getenv("LOG_LEVEL", "INFO"),
                    format="%(asctime)s %(levelname)s %(message)s")
log = logging.getLogger("ga6-worker")

GA6_URL = "https://exam.sanand.workers.dev/tds-2026-09-ga6"
REPO = os.getenv("GITHUB_REPOSITORY", "water-guardian-blue/ga6-autonomous-agent")
BRANCH = os.getenv("GITHUB_BRANCH", "main")
QUESTION_ID = "q-night-chart-server"
POLL_SECONDS = max(30, int(os.getenv("POLL_SECONDS", "30")))
DATA_DIR = Path(os.getenv("DATA_DIR", "/data"))
STATE_PATH = DATA_DIR / "storage_state.json"
STATUS_PATH = DATA_DIR / "status.json"
REPORT_PATH = DATA_DIR / "last_report.json"
README_PATH = Path(__file__).with_name("README.md")
EXTRACT_PATH = Path(__file__).with_name("extract.txt")

app = FastAPI(title="GA6 Chart Monitor", version="0.2.0")
stop_event = asyncio.Event()
monitor_task: asyncio.Task | None = None
runtime_status: dict[str, Any] = {
    "state": "waiting_for_auth",
    "authenticated": False,
    "last_check_utc": None,
    "last_message": "Waiting for browser authentication. Run bootstrap_auth.py once.",
    "chart_available": False,
    "last_submission": None,
}


class BootstrapPayload(BaseModel):
    storage_state: dict[str, Any]


def save_status() -> None:
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    STATUS_PATH.write_text(json.dumps(runtime_status, indent=2), encoding="utf-8")


def set_status(**kwargs: Any) -> None:
    runtime_status.update(kwargs)
    save_status()


def safe_int(value: Any) -> int | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        if not math.isfinite(float(value)):
            return None
        rounded = round(float(value))
        return int(rounded) if abs(float(value) - rounded) <= 1e-6 else None
    if isinstance(value, str):
        cleaned = value.replace(",", "").replace("$", "").strip()
        if re.fullmatch(r"-?\d+(?:\.0+)?", cleaned):
            return int(float(cleaned))
    return None


def date_code(value: Any) -> str | None:
    if value is None:
        return None
    match = re.search(r"\b(D\d{1,2})\b", str(value), flags=re.I)
    if not match:
        return None
    return f"D{int(match.group(1)[1:]):02d}"


def chart_extract_script() -> str:
    return r"""() => {
      const bodyText = document.body ? document.body.innerText : "";
      const assignmentMatches = [];
      const patterns = [
        /assignment(?:\s+id)?\s*(?:is|:|#)\s*([A-Za-z0-9_-]{3,100})/ig,
        /assignment\s+([A-Za-z0-9_-]{3,100})/ig
      ];
      for (const p of patterns) {
        let m;
        while ((m = p.exec(bodyText)) !== null) assignmentMatches.push(m[1]);
      }
      const charts = [];
      try {
        for (const c of [...document.querySelectorAll("canvas")]) {
          let inst = null;
          if (window.Chart && typeof window.Chart.getChart === "function") {
            try { inst = window.Chart.getChart(c); } catch (_) {}
          }
          if (inst && inst.data) {
            charts.push({
              kind: "chartjs",
              labels: inst.data.labels || [],
              datasets: (inst.data.datasets || []).map(ds => ({
                label: ds.label || "", data: ds.data || []
              }))
            });
          }
        }
      } catch (_) {}
      try {
        for (const el of [...document.querySelectorAll(".js-plotly-plot")]) {
          if (el.data) charts.push({
            kind: "plotly",
            traces: el.data.map(t => ({name: t.name || "", x: t.x || [], y: t.y || []}))
          });
        }
      } catch (_) {}
      try {
        if (window.Highcharts && window.Highcharts.charts) {
          for (const ch of window.Highcharts.charts.filter(Boolean)) {
            const opts = ch.userOptions || {};
            charts.push({
              kind: "highcharts",
              categories: (opts.xAxis && opts.xAxis.categories) || [],
              series: (opts.series || []).map(s => ({
                name: s.name || "",
                data: (s.data || []).map(p => ({name: p.name, x: p.x, y: p.y}))
              }))
            });
          }
        }
      } catch (_) {}
      try {
        for (const el of [...document.querySelectorAll("div, canvas")]) {
          if (el.__ec_inner__ && window.echarts && window.echarts.getInstanceByDom) {
            const inst = window.echarts.getInstanceByDom(el);
            if (inst) {
              const opt = inst.getOption();
              charts.push({
                kind: "echarts",
                categories: (opt.xAxis || []).flatMap(x => x.data || []),
                series: (opt.series || []).map(s => ({name: s.name || "", data: s.data || []}))
              });
            }
          }
        }
      } catch (_) {}
      const svgText = [...document.querySelectorAll("svg text")]
        .map(x => (x.textContent || "").trim()).filter(Boolean);
      const semanticMarks = [...document.querySelectorAll(
        "svg [aria-label], svg [data-label], svg [data-value], svg circle, svg rect, [role='img'] [aria-label]"
      )].slice(0, 500).map(el => ({
        tag: el.tagName,
        aria: el.getAttribute("aria-label"),
        label: el.getAttribute("data-label"),
        value: el.getAttribute("data-value"),
        title: el.getAttribute("title")
      }));
      return {bodyText, assignmentMatches: [...new Set(assignmentMatches)],
              charts, svgText, semanticMarks,
              canvasCount: document.querySelectorAll("canvas").length,
              svgCount: document.querySelectorAll("svg").length};
    }"""


async def get_snapshot(page: Page) -> dict[str, Any]:
    return await page.evaluate(chart_extract_script())


def pairs_from_structured(snapshot: dict[str, Any]) -> dict[str, int]:
    pairs: dict[str, int] = {}
    conflicts: set[str] = set()

    def add(label: Any, value: Any) -> None:
        code = date_code(label)
        number = safe_int(value)
        if not code or number is None:
            return
        if code in pairs and pairs[code] != number:
            conflicts.add(code)
        else:
            pairs[code] = number

    for chart in snapshot.get("charts", []):
        kind = chart.get("kind")
        if kind == "chartjs":
            labels = chart.get("labels", [])
            for ds in chart.get("datasets", []):
                for idx, value in enumerate(ds.get("data", [])):
                    if idx < len(labels):
                        add(labels[idx], value)
        elif kind == "plotly":
            for trace in chart.get("traces", []):
                for label, value in zip(trace.get("x", []), trace.get("y", [])):
                    add(label, value)
        elif kind == "highcharts":
            categories = chart.get("categories", [])
            for series in chart.get("series", []):
                for idx, point in enumerate(series.get("data", [])):
                    label = point.get("name")
                    if label is None and idx < len(categories):
                        label = categories[idx]
                    add(label, point.get("y"))
        elif kind == "echarts":
            categories = chart.get("categories", [])
            for series in chart.get("series", []):
                for idx, point in enumerate(series.get("data", [])):
                    if isinstance(point, dict):
                        label, value = point.get("name"), point.get("value")
                    elif isinstance(point, (list, tuple)) and len(point) >= 2:
                        label, value = point[0], point[1]
                    else:
                        label = categories[idx] if idx < len(categories) else None
                        value = point
                    if label is None and idx < len(categories):
                        label = categories[idx]
                    add(label, value)
    if conflicts:
        raise ValueError("Conflicting values for " + ", ".join(sorted(conflicts)))
    return pairs


async def pairs_from_tooltips(page: Page) -> dict[str, int]:
    pairs: dict[str, int] = {}
    visited: set[tuple[int, int]] = set()
    for selector in ["svg circle", "svg rect[class*='bar']", "[class*='point']", "[class*='bar']"]:
        try:
            locator = page.locator(selector)
            for idx in range(min(await locator.count(), 250)):
                item = locator.nth(idx)
                box = await item.bounding_box(timeout=400)
                if not box or box["width"] <= 0 or box["height"] <= 0:
                    continue
                cx, cy = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
                key = (round(cx), round(cy))
                if key in visited:
                    continue
                visited.add(key)
                await page.mouse.move(cx, cy)
                await page.wait_for_timeout(100)
                tooltip = ""
                for tip_sel in ["[role='tooltip']", ".highcharts-tooltip", ".chartjs-tooltip", ".tooltip"]:
                    try:
                        tip = page.locator(tip_sel).last
                        if await tip.count() and await tip.is_visible():
                            tooltip = await tip.inner_text(timeout=300)
                            if tooltip:
                                break
                    except Exception:
                        pass
                if not tooltip:
                    continue
                code_match = re.search(r"\bD\d{1,2}\b", tooltip, re.I)
                nums = re.findall(r"(?<![A-Za-z])\$?\s*(-?\d[\d,]*)(?![A-Za-z])", tooltip)
                if code_match and nums:
                    code = date_code(code_match.group(0))
                    value = safe_int(nums[-1])
                    if code and value is not None:
                        if code in pairs and pairs[code] != value:
                            raise ValueError(f"Conflicting tooltip values for {code}")
                        pairs[code] = value
        except ValueError:
            raise
        except Exception:
            continue
    return pairs


def infer_assignment(snapshot: dict[str, Any]) -> str | None:
    matches = list(dict.fromkeys(str(x).strip() for x in snapshot.get("assignmentMatches", []) if str(x).strip()))
    if len(matches) == 1:
        return matches[0]
    text = snapshot.get("bodyText", "")
    found = list(dict.fromkeys(re.findall(
        r"Assignment\s*(?:ID)?\s*(?:is|:|#)\s*([A-Za-z0-9_-]{3,100})",
        text, flags=re.I
    )))
    return found[0] if len(found) == 1 else None


def validate_report(assignment: str | None, values: dict[str, int]) -> dict[str, Any]:
    if not assignment:
        raise ValueError("Could not unambiguously identify the assignment ID shown on the chart.")
    if not values:
        raise ValueError("No date/revenue pairs were extracted.")
    ordered = sorted(values, key=lambda x: int(x[1:]))
    indexes = [int(x[1:]) for x in ordered]
    if indexes[0] != 1 or indexes != list(range(1, indexes[-1] + 1)):
        raise ValueError("Date codes are missing or non-contiguous; refusing to publish.")
    if any(not isinstance(values[k], int) or isinstance(values[k], bool) for k in ordered):
        raise ValueError("Revenue values must be whole-dollar integers.")
    return {"assignment": assignment, "values": {k: values[k] for k in ordered}}


def gh_headers(token: str) -> dict[str, str]:
    return {
        "Authorization": f"Bearer {token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
        "Content-Type": "application/json",
    }


def gh_request(method: str, url: str, token: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
    response = requests.request(method, url, headers=gh_headers(token), json=payload, timeout=30)
    if response.status_code >= 300:
        raise RuntimeError(f"GitHub API HTTP {response.status_code}: {response.text[:300]}")
    return response.json()


def publish_one_commit(report: dict[str, Any], token: str) -> tuple[str, str]:
    api = "https://api.github.com"
    ref_url = f"{api}/repos/{REPO}/git/ref/heads/{BRANCH}"
    ref = gh_request("GET", ref_url, token)
    parent_sha = ref["object"]["sha"]
    parent = gh_request("GET", f"{api}/repos/{REPO}/git/commits/{parent_sha}", token)
    base_tree = parent["tree"]["sha"]
    contents = {
        "report.json": json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        "README.md": README_PATH.read_text(encoding="utf-8"),
        "extract.txt": EXTRACT_PATH.read_text(encoding="utf-8"),
    }
    entries = []
    for path, content in contents.items():
        blob = gh_request("POST", f"{api}/repos/{REPO}/git/blobs", token,
                          {"content": content, "encoding": "utf-8"})
        entries.append({"path": path, "mode": "100644", "type": "blob", "sha": blob["sha"]})
    tree = gh_request("POST", f"{api}/repos/{REPO}/git/trees", token,
                      {"base_tree": base_tree, "tree": entries})
    commit = gh_request("POST", f"{api}/repos/{REPO}/git/commits", token, {
        "message": "Publish verified GA6 chart revenue report",
        "tree": tree["sha"], "parents": [parent_sha]
    })
    gh_request("PATCH", ref_url, token, {"sha": commit["sha"], "force": False})
    permalink = f"https://github.com/{REPO}/blob/{commit['sha']}/report.json"
    return commit["sha"], permalink


async def submit_permalink(page: Page, permalink: str) -> str:
    field = page.get_by_label(re.compile("GitHub report permalink", re.I))
    if await field.count() == 0:
        field = page.locator("input[placeholder*='GitHub'], input[name*='permalink'], input[id*='permalink']").first
    if await field.count() == 0:
        raise RuntimeError("Could not find the GitHub report permalink input.")
    await field.fill(permalink)
    button = page.get_by_role("button", name=re.compile("Submit and grade", re.I)).first
    if await button.count() == 0:
        raise RuntimeError("Could not find the Submit and grade button.")
    await button.click()
    await page.wait_for_timeout(1800)
    text = await page.locator("body").inner_text()
    if "Correct!" in text:
        return "Correct!"
    if "Incorrect. Try again." in text:
        return "Incorrect. Try again."
    return "Submitted; grader response not recognised."


async def process_chart(chart_url: str, page: Page) -> None:
    set_status(state="chart_detected", chart_available=True, last_message="Chart detected; extracting revenue values.")
    await page.goto(chart_url, wait_until="domcontentloaded", timeout=60000)
    await page.wait_for_timeout(2000)
    snapshot = await get_snapshot(page)
    assignment = infer_assignment(snapshot)
    values = pairs_from_structured(snapshot)
    if not values:
        values = await pairs_from_tooltips(page)
    report = validate_report(assignment, values)
    report_hash = hashlib.sha256(json.dumps(report, sort_keys=True).encode()).hexdigest()
    if runtime_status.get("last_report_hash") == report_hash:
        set_status(state="already_submitted", last_message="This exact report was already submitted.")
        return

    token = os.getenv("GITHUB_TOKEN", "")
    if len(token) < 20:
        set_status(state="needs_github_token", last_message="Chart data was extracted, but GITHUB_TOKEN is not configured.")
        return

    commit_sha, permalink = await asyncio.to_thread(publish_one_commit, report, token)
    REPORT_PATH.write_text(json.dumps(report, indent=2), encoding="utf-8")
    await page.goto(GA6_URL, wait_until="domcontentloaded", timeout=60000)
    await page.wait_for_timeout(1200)
    result = await submit_permalink(page, permalink)

    set_status(
        state="submitted" if result == "Correct!" else "submitted_needs_review",
        last_message=result,
        last_submission=result,
        last_report_hash=report_hash if result == "Correct!" else None,
        commit_sha=commit_sha,
        report_permalink=permalink,
        extracted_dates=len(report["values"]),
    )


async def monitor_loop() -> None:
    while not stop_event.is_set():
        if not STATE_PATH.exists():
            set_status(state="waiting_for_auth", authenticated=False,
                       last_message="Waiting for one-time browser authentication bootstrap.")
            await asyncio.sleep(POLL_SECONDS)
            continue
        try:
            async with async_playwright() as p:
                browser = await p.chromium.launch(headless=True)
                context: BrowserContext = await browser.new_context(storage_state=str(STATE_PATH))
                page = await context.new_page()
                await page.goto(GA6_URL, wait_until="domcontentloaded", timeout=60000)
                await page.wait_for_timeout(1000)
                body = await page.locator("body").inner_text(timeout=5000)
                if "You are logged in as" not in body:
                    set_status(state="auth_expired", authenticated=False,
                               last_message="Exam login expired. Run bootstrap_auth.py again.")
                    await browser.close()
                    await asyncio.sleep(POLL_SECONDS)
                    continue

                set_status(state="monitoring", authenticated=True, last_message="Signed in; checking chart availability every 30 seconds.")
                while not stop_event.is_set():
                    await page.goto(GA6_URL, wait_until="domcontentloaded", timeout=60000)
                    await page.wait_for_timeout(900)
                    set_status(last_check_utc=time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                               state="monitoring", chart_available=False,
                               last_message="No chart link visible; next check in 30 seconds.")
                    link = page.get_by_role("link", name=re.compile("Open your chart", re.I)).first
                    chart_url = None
                    if await link.count():
                        href = await link.get_attribute("href")
                        if href and "questionData" in href and f"questionId={QUESTION_ID}" in href:
                            chart_url = href
                    if not chart_url:
                        refresh = page.get_by_role("button", name=re.compile("Refresh status", re.I)).first
                        if await refresh.count():
                            try:
                                await refresh.click(timeout=2500)
                                await page.wait_for_timeout(700)
                                link = page.get_by_role("link", name=re.compile("Open your chart", re.I)).first
                                if await link.count():
                                    href = await link.get_attribute("href")
                                    if href and "questionData" in href and f"questionId={QUESTION_ID}" in href:
                                        chart_url = href
                            except Exception:
                                pass
                    if chart_url:
                        try:
                            await process_chart(chart_url, page)
                        except Exception as exc:
                            log.exception("Chart processing failed (%s)", type(exc).__name__)
                            set_status(state="chart_processing_failed", chart_available=True,
                                       last_message=f"Chart detected but processing failed ({type(exc).__name__}); check worker logs.")
                    await asyncio.sleep(POLL_SECONDS)
                await context.close()
                await browser.close()
        except Exception as exc:
            log.exception("Monitor loop error (%s)", type(exc).__name__)
            set_status(state="worker_error", last_message=f"Monitor error: {type(exc).__name__}")
            await asyncio.sleep(POLL_SECONDS)


@app.on_event("startup")
async def startup() -> None:
    global monitor_task
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    if STATUS_PATH.exists():
        try:
            runtime_status.update(json.loads(STATUS_PATH.read_text(encoding="utf-8")))
        except Exception:
            pass
    monitor_task = asyncio.create_task(monitor_loop())


@app.on_event("shutdown")
async def shutdown() -> None:
    stop_event.set()
    if monitor_task:
        monitor_task.cancel()


@app.get("/")
async def root() -> dict[str, Any]:
    return {"service": "GA6 chart monitor", "status": runtime_status.get("state")}


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@app.get("/status")
async def status() -> dict[str, Any]:
    keys = [
        "state", "authenticated", "last_check_utc", "last_message",
        "chart_available", "last_submission", "commit_sha",
        "report_permalink", "extracted_dates"
    ]
    return {key: runtime_status.get(key) for key in keys}


@app.post("/bootstrap")
async def bootstrap(
    payload: BootstrapPayload,
    x_bootstrap_token: str | None = Header(default=None),
) -> dict[str, str]:
    expected = os.getenv("BOOTSTRAP_TOKEN", "")
    if len(expected) < 32 or not x_bootstrap_token or not hmac.compare_digest(expected, x_bootstrap_token):
        raise HTTPException(status_code=403, detail="Forbidden")
    raw = json.dumps(payload.storage_state)
    if len(raw) > 2_000_000:
        raise HTTPException(status_code=413, detail="Storage state too large")
    if not isinstance(payload.storage_state.get("cookies", []), list):
        raise HTTPException(status_code=400, detail="Invalid storage state")
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(raw, encoding="utf-8")
    try:
        os.chmod(STATE_PATH, 0o600)
    except Exception:
        pass
    set_status(state="auth_received", authenticated=False,
               last_message="Browser state received; checking IITM exam login.")
    return {"status": "saved", "message": "Browser storage received securely."}
