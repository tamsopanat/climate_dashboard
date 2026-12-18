#!/usr/bin/env python3
"""Fetch real climate & PM2.5 data from CMUCCDC Open APIs into data/ without storing API keys."""

from __future__ import annotations

import json
import math
import os
import ssl
import sys
import time
import urllib.error
import urllib.request
from collections import defaultdict
from datetime import datetime, timezone, timedelta
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent))
from forecast_avg_temp import forecast_avg_temp

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data"

NORTHERN_PROVINCE_BY_ID = {
    "38": "จังหวัดเชียงใหม่",
    "39": "จังหวัดลำพูน",
    "40": "จังหวัดลำปาง",
    "41": "จังหวัดอุตรดิตถ์",
    "42": "จังหวัดแพร่",
    "43": "จังหวัดน่าน",
    "44": "จังหวัดพะเยา",
    "45": "จังหวัดเชียงราย",
    "46": "จังหวัดแม่ฮ่องสอน",
}

USER_SITES = [
    {"id": "usr_saraphi", "name": "โรงเรียนสารภีพิทยาคม", "desc": "ต.ยางเนิ้ง อ.สารภี จ.เชียงใหม่", "type": "โรงเรียน", "lat": 18.71188, "lng": 99.03343, "count": 4, "mock_temp": 31.0},
    {"id": "usr_maetha", "name": "โรงเรียนบ้านศาลาแม่ทา", "desc": "ต.ทาสบเส้า อ.แม่ทา จ.ลำพูน", "type": "โรงเรียน", "lat": 18.461834, "lng": 99.135835, "count": 3, "mock_temp": 30.5},
    {"id": "usr_maechaem", "name": "องค์การบริหารส่วนตำบลกองแขก", "desc": "อ.แม่แจ่ม จ.เชียงใหม่", "type": "อปท. / อบต.", "lat": 18.435577, "lng": 98.392586, "count": 6, "mock_temp": 28.5},
    {"id": "usr_maechan", "name": "โรงพยาบาลส่งเสริมสุขภาพตำบลสันทราย", "desc": "อ.แม่จัน จ.เชียงราย", "type": "รพ.สต.", "lat": 20.1830466, "lng": 99.8870905, "count": 4, "mock_temp": 31.4},
    {"id": "usr_omkoi", "name": "โรงพยาบาลส่งเสริมสุขภาพตำบลบ้านยางเปียง", "desc": "อ.อมก๋อย จ.เชียงใหม่", "type": "รพ.สต.", "lat": 17.776588, "lng": 98.489699, "count": 3, "mock_temp": 29.2},
    {"id": "usr_chiangdao", "name": "โรงพยาบาลส่งเสริมสุขภาพตำบลบ้านแม่นะ", "desc": "อ.เชียงดาว จ.เชียงใหม่", "type": "รพ.สต.", "lat": 19.327907, "lng": 98.954154, "count": 4, "mock_temp": 29.8},
    {"id": "usr_cholae", "name": "โรงพยาบาลส่งเสริมสุขภาพตำบลบ้านช่อแล", "desc": "ต.ช่อแล อ.แม่แตง จ.เชียงใหม่", "type": "รพ.สต.", "lat": 19.1369239, "lng": 99.0121616, "count": 3, "mock_temp": 31.0},
    {"id": "usr_soppoeng", "name": "โรงพยาบาลส่งเสริมสุขภาพตำบลบ้านปางม่วง", "desc": "ต.สบเปิง อ.แม่แตง จ.เชียงใหม่", "type": "รพ.สต.", "lat": 19.106529, "lng": 98.832392, "count": 3, "mock_temp": 30.2},
]


def load_api_key() -> str:
    key = os.environ.get("CMUCCDC_API_KEY", "").strip()
    if key:
        return key
    env_file = ROOT / ".env"
    if env_file.exists():
        for line in env_file.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("CMUCCDC_API_KEY="):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    raise RuntimeError("Set CMUCCDC_API_KEY in environment or .env before running.")


def fetch_json(url: str, api_key: str, *, insecure_ssl: bool = False, use_query_key: bool = False, timeout: int = 30):
    ctx = ssl._create_unverified_context() if insecure_ssl else None
    headers = {"User-Agent": "LHS-Climate-Dashboard/1.0"}
    if use_query_key:
        sep = "&" if "?" in url else "?"
        url = f"{url}{sep}apikey={api_key}"
    else:
        headers["Authorization"] = f"Bearer {api_key}"
    req = urllib.request.Request(url, headers=headers)
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:
        return json.loads(resp.read().decode("utf-8", errors="replace"))


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    r = 6371.0
    d_lat = math.radians(lat2 - lat1)
    d_lon = math.radians(lon2 - lon1)
    a = (
        math.sin(d_lat / 2) ** 2
        + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2)) * math.sin(d_lon / 2) ** 2
    )
    return 2 * r * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def format_dist(km: float) -> str:
    return f"{round(km * 1000)} ม." if km < 1.0 else f"{km:.1f} กม."


def to_float(val) -> float | None:
    if val in (None, "", "null"):
        return None
    try:
        n = float(val)
        return n if math.isfinite(n) else None
    except (TypeError, ValueError):
        return None


def parse_history_rows(payload) -> list[dict]:
    if isinstance(payload, list):
        return payload
    if isinstance(payload, dict):
        for key in ("value", "data", "records", "rows"):
            if isinstance(payload.get(key), list):
                return payload[key]
    return []


def build_daily_observed(rows: list[dict]) -> list[dict]:
    daily_pm: dict[str, list[float]] = defaultdict(list)
    daily_temp: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        dt = (row.get("log_datetime") or row.get("datetime") or row.get("date") or "")[:10]
        if len(dt) != 10:
            continue
        pv = to_float(row.get("pm25") if row.get("pm25") is not None else row.get("log_pm25"))
        if pv is not None:
            daily_pm[dt].append(pv)
        tv = to_float(row.get("temp") if row.get("temp") is not None else row.get("avg_temp"))
        if tv is not None and tv > 0:
            daily_temp[dt].append(tv)
    observed = []
    for dt in sorted(daily_pm.keys()):
        pm_avg = round(sum(daily_pm[dt]) / len(daily_pm[dt]), 1)
        t_avg = (
            round(sum(daily_temp[dt]) / len(daily_temp[dt]), 1)
            if daily_temp.get(dt)
            else None
        )
        observed.append({"date": dt, "pm25": pm_avg, "temp": t_avg})
    return observed


def build_daily_temp_df(rows: list[dict]) -> pd.DataFrame:
    """Aggregate hourly station rows into daily avg_temp, max_temp, min_temp, samples."""
    daily_temp: dict[str, list[float]] = defaultdict(list)
    for row in rows:
        dt = (row.get("log_datetime") or row.get("datetime") or row.get("date") or "")[:10]
        if len(dt) != 10:
            continue
        tv = to_float(row.get("temp") if row.get("temp") is not None else row.get("avg_temp"))
        if tv is not None and tv > 0:
            daily_temp[dt].append(tv)
    records = []
    for dt in sorted(daily_temp.keys()):
        vals = daily_temp[dt]
        records.append({
            "date": dt,
            "avg_temp": round(sum(vals) / len(vals), 2),
            "max_temp": round(max(vals), 2),
            "min_temp": round(min(vals), 2),
            "samples": len(vals),
        })
    return pd.DataFrame(records, columns=["date", "avg_temp", "max_temp", "min_temp", "samples"])


def forecast_site_temp(
    ranked: list[dict],
    hist_station: dict,
    primary_rows: list[dict],
    db_rows_by_id: dict[str, list[dict]],
    history_raw_by_id: dict[str, dict],
) -> tuple[str | None, str | None, list[dict], dict[str, float]]:
    """Run forecast_avg_temp on the site's history station or nearest station with temp data."""
    candidates: list[tuple[dict, list[dict]]] = [(hist_station, primary_rows)]
    for st in ranked:
        if st["id"] == hist_station["id"]:
            continue
        rows = (
            db_rows_by_id.get(st["id"])
            or db_rows_by_id.get(st.get("dustboy_id", ""))
            or (history_raw_by_id.get(st["id"]) or {}).get("value")
            or []
        )
        if rows:
            candidates.append((st, rows))

    for st, rows in candidates:
        df = build_daily_temp_df(rows)
        if len(df) < 10:
            continue
        try:
            fc_df = forecast_avg_temp(df, horizon=7)
        except ValueError:
            continue
        obs_temp_by_date = {
            r.date: round(float(r.avg_temp), 1)
            for r in df.itertuples(index=False)
        }
        return (
            st["id"],
            st["name"],
            [
                {
                    "date": r.date.strftime("%Y-%m-%d"),
                    "h": int(r.day_ahead),
                    "temp": round(float(r.avg_temp_forecast), 1),
                }
                for r in fc_df.itertuples(index=False)
            ],
            obs_temp_by_date,
        )
    return None, None, [], {}


def load_monthly_database_rows(api_key: str, bkk_now: datetime) -> dict[str, list[dict]]:
    """Fetch all-station monthly archives (/api/dustboy/database/{yyyy}{mm}) in 2 bulk calls."""
    first_of_month = bkk_now.replace(day=1)
    prev_month = first_of_month - timedelta(days=1)
    months = sorted({prev_month.strftime("%Y%m"), bkk_now.strftime("%Y%m")})
    rows_by_station: dict[str, list[dict]] = defaultdict(list)
    for ym in months:
        db_path = DATA_DIR / f"database_{ym}.json"
        payload = None
        try:
            payload = fetch_json(
                f"https://open-api.cmuccdc.org/api/dustboy/database/{ym}",
                api_key,
                use_query_key=True,
                timeout=180,
            )
            db_path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError, OSError) as exc:
            err_label = f"HTTP {exc.code}" if isinstance(exc, urllib.error.HTTPError) else str(exc)
            if db_path.exists():
                print(f"  Using cached {db_path.name} (API error: {err_label})")
                payload = json.loads(db_path.read_text(encoding="utf-8"))
            else:
                print(f"  Skipping database/{ym} ({err_label})")
        for row in parse_history_rows(payload):
            sid = str(
                row.get("dustboy_id")
                or row.get("station_id")
                or row.get("source_id")
                or row.get("id")
                or ""
            ).strip()
            if sid:
                nested = row.get("value")
                if isinstance(nested, list):
                    rows_by_station[sid].extend(nested)
                else:
                    rows_by_station[sid].append(row)
    return rows_by_station


def main() -> None:
    api_key = load_api_key()
    DATA_DIR.mkdir(parents=True, exist_ok=True)
    bkk_tz = timezone(timedelta(hours=7))
    bkk_now = datetime.now(bkk_tz)

    print("1/3 Fetching live stations from open-api.cmuccdc.org...")
    stations_path = DATA_DIR / "dustboy_stations.json"
    try:
        raw_stations = fetch_json(
            "https://open-api.cmuccdc.org/api/dustboy/stations", api_key, use_query_key=True
        )
        stations_path.write_text(
            json.dumps(raw_stations, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except urllib.error.HTTPError as exc:
        if exc.code == 401 and stations_path.exists():
            print(f"  Using cached {stations_path.name} (API rate limit: {exc})")
            raw_stations = json.loads(stations_path.read_text(encoding="utf-8"))
        else:
            raise

    print("2/3 Fetching 7-day PM2.5 forecast from pm25_migration.cmuccdc.org...")
    forecast_path = DATA_DIR / "stations_forecast.json"
    try:
        raw_forecast = fetch_json(
            "https://pm25_migration.cmuccdc.org/v1/stations/forecast", api_key, insecure_ssl=True
        )
        forecast_path.write_text(
            json.dumps(raw_forecast, ensure_ascii=False, indent=2), encoding="utf-8"
        )
    except urllib.error.HTTPError as exc:
        if exc.code == 401 and forecast_path.exists():
            print(f"  Using cached {forecast_path.name} (API rate limit: {exc})")
            raw_forecast = json.loads(forecast_path.read_text(encoding="utf-8"))
        else:
            raise

    # Normalize live stations
    stations = []
    temp_stations = []
    for s in raw_stations:
        lat = to_float(s.get("dustboy_lat"))
        lng = to_float(s.get("dustboy_lon"))
        pm25 = to_float(s.get("pm25"))
        if lat is None or lng is None or pm25 is None:
            continue
        temp = to_float(s.get("temp"))
        if temp is not None and temp <= 0:
            temp = None
        humid = to_float(s.get("humid"))
        item = {
            "id": str(s.get("id", "")),
            "dustboy_id": s.get("dustboy_id") or "",
            "name": (s.get("dustboy_name") or "").strip(),
            "lat": lat,
            "lng": lng,
            "pm25": round(pm25, 1),
            "temp": round(temp, 1) if temp is not None else None,
            "humid": round(humid, 1) if humid is not None and humid > 0 else None,
            "log_datetime": s.get("log_datetime") or "",
        }
        stations.append(item)
        if item["temp"] is not None:
            temp_stations.append(item)

    # Fill missing station temp from nearest valid temp sensor (or 30.5 fallback) so map/risk always has numeric temp
    for item in stations:
        if item["temp"] is None:
            if temp_stations:
                nearest_t = min(temp_stations, key=lambda ts: haversine_km(item["lat"], item["lng"], ts["lat"], ts["lng"]))
                item["temp"] = nearest_t["temp"]
            else:
                item["temp"] = 30.5
            item["tempEstimated"] = True

    forecast_stations = [
        fs for fs in raw_forecast.get("stations", [])
        if to_float(fs.get("lat")) is not None and to_float(fs.get("lon")) is not None and fs.get("forecasts")
    ]

    print("3/4 Fetching monthly all-station archive (/api/dustboy/database/{yyyy}{mm})...")
    db_rows_by_id = load_monthly_database_rows(api_key, bkk_now)

    print("4/4 Building site feeds (using bulk archive first, fallback to cached/single data30day)...")
    history_path = DATA_DIR / "station_history.json"
    history_raw_by_id = (
        json.loads(history_path.read_text(encoding="utf-8")) if history_path.exists() else {}
    )
    site_feeds = {}
    for site in USER_SITES:
        ranked = sorted(
            stations,
            key=lambda st: haversine_km(site["lat"], site["lng"], st["lat"], st["lng"]),
        )
        local_list = []
        for st in ranked[: site["count"]]:
            dist_km = haversine_km(site["lat"], site["lng"], st["lat"], st["lng"])
            local_list.append({
                "id": st["id"],
                "name": st["name"],
                "type": f"DustBoy ({st['dustboy_id']})" if st["dustboy_id"] else "DustBoy Sensor",
                "dist": format_dist(dist_km),
                "pm25": st["pm25"],
                "temp": st["temp"],
                "lat": st["lat"],
                "lng": st["lng"],
                "log_datetime": st["log_datetime"],
            })

        primary = ranked[0]
        sid = primary["id"]
        hist_station = primary

        # Prefer bulk /database/{yyyy}{mm} rows matched by numeric id or dustboy_id
        bulk_rows = db_rows_by_id.get(sid) or db_rows_by_id.get(primary.get("dustboy_id", "")) or []
        if not bulk_rows:
            for candidate in ranked[:5]:
                cid = candidate["id"]
                c_bulk = db_rows_by_id.get(cid) or db_rows_by_id.get(candidate.get("dustboy_id", "")) or []
                if c_bulk:
                    bulk_rows = c_bulk
                    sid = cid
                    hist_station = candidate
                    break

        if bulk_rows:
            source_rows = bulk_rows
            observed = build_daily_observed(bulk_rows)
        else:
            # Check existing cached station_history.json first; fetch at most 1 uncached primary station
            for candidate in ranked[:5]:
                cid = candidate["id"]
                if (history_raw_by_id.get(cid) or {}).get("value"):
                    sid = cid
                    hist_station = candidate
                    break
            if not (history_raw_by_id.get(sid) or {}).get("value"):
                try:
                    history_raw_by_id[sid] = fetch_json(
                        f"https://open-api.cmuccdc.org/api/dustboy/data30day/{sid}",
                        api_key,
                        use_query_key=True,
                    )
                    time.sleep(0.6)
                except Exception as exc:
                    print(f"  Warning: history fetch failed for station {sid}: {exc}")
                    history_raw_by_id.setdefault(sid, {"value": []})
            source_rows = history_raw_by_id[sid].get("value") or []
            observed = build_daily_observed(source_rows)

        temp_fc_sid, temp_fc_name, forecast_temp, obs_temp_by_date = forecast_site_temp(
            ranked, hist_station, source_rows, db_rows_by_id, history_raw_by_id
        )
        if obs_temp_by_date:
            for row in observed:
                if row.get("temp") is None and row["date"] in obs_temp_by_date:
                    row["temp"] = obs_temp_by_date[row["date"]]

        nearest_fc = min(
            forecast_stations,
            key=lambda fs: haversine_km(site["lat"], site["lng"], float(fs["lat"]), float(fs["lon"])),
        )
        fc_dist_km = haversine_km(site["lat"], site["lng"], float(nearest_fc["lat"]), float(nearest_fc["lon"]))

        site_feeds[site["id"]] = {
            "primaryStationId": primary["id"],
            "primaryStationName": primary["name"],
            "historyStationId": sid,
            "historyStationName": hist_station["name"],
            "basePM": primary["pm25"],
            "baseTemp": primary["temp"] or site["mock_temp"],
            "stations": local_list,
            "observed": observed,
            "forecastStationId": nearest_fc.get("station_id"),
            "forecastStationName": nearest_fc.get("name"),
            "forecastDistKm": round(fc_dist_km, 2),
            "forecastPm25": [
                {
                    "date": f["date"],
                    "h": f["h"],
                    "pm25": round(float(f["pm25"]), 1),
                    "level": f.get("level"),
                    "level_th": f.get("level_th", ""),
                }
                for f in nearest_fc.get("forecasts", [])[:7]
            ],
            "forecastTempStationId": temp_fc_sid,
            "forecastTempStationName": temp_fc_name,
            "forecastTemp": forecast_temp,
        }

    (DATA_DIR / "station_history.json").write_text(
        json.dumps(history_raw_by_id, ensure_ascii=False, indent=2), encoding="utf-8"
    )

    snapshot = {
        "source": "cmuccdc-live",
        "fetchedAt": datetime.now(bkk_tz).isoformat(timespec="seconds"),
        "issueDate": raw_forecast.get("issue_date") or datetime.now(bkk_tz).strftime("%Y-%m-%d"),
        "forecastNote": raw_forecast.get("note", ""),
        "stations": [
            {
                "name": st["name"],
                "type": f"DustBoy ({st['dustboy_id']})" if st["dustboy_id"] else "DustBoy Sensor",
                "pm25": st["pm25"],
                "temp": st["temp"],
                "lat": st["lat"],
                "lng": st["lng"],
                "log_datetime": st["log_datetime"],
            }
            for st in stations
        ],
        "siteFeeds": site_feeds,
    }
    (DATA_DIR / "climate-snapshot.js").write_text(
        "// Auto-generated from CMUCCDC Open APIs by scripts/fetch_climate_data.py (no API keys included)\n"
        f"globalThis.LHS_CLIMATE_DATA = {json.dumps(snapshot, ensure_ascii=False)};\n",
        encoding="utf-8",
    )
    print(
        f"Saved data/: stations={len(stations)}, forecastStations={len(forecast_stations)}, "
        f"siteFeeds={len(site_feeds)}, issueDate={snapshot['issueDate']}"
    )
    export_sensor_summary_excel(raw_stations)


def export_sensor_summary_excel(raw_stations: list[dict], out_path: Path | None = None) -> None:
    """Export 5km/10km sensor proximity & northern summary workbook from data/dustboy_stations.json."""
    try:
        import openpyxl
        from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
        from openpyxl.utils import get_column_letter
    except ImportError:
        print("Skipping Excel summary export (openpyxl not installed).")
        return

    out_path = out_path or (ROOT / "ccdc_sensors_within_5km_summary.xlsx")
    valid_stations = []
    for st in raw_stations:
        try:
            lat = float(st.get("dustboy_lat"))
            lon = float(st.get("dustboy_lon"))
        except (TypeError, ValueError):
            continue
        if not (-90 <= lat <= 90 and -180 <= lon <= 180) or (lat == 0 and lon == 0):
            continue
        valid_stations.append((st, lat, lon))

    northern_provinces = list(NORTHERN_PROVINCE_BY_ID.values())
    prov_counts = defaultdict(int)
    for st, _, _ in valid_stations:
        pid = str(st.get("province_id") or "").strip()
        if pid in NORTHERN_PROVINCE_BY_ID:
            prov_counts[NORTHERN_PROVINCE_BY_ID[pid]] += 1

    total_all = len(valid_stations)
    total_northern = sum(prov_counts[p] for p in northern_provinces)

    wb = openpyxl.Workbook()
    ws1 = wb.active
    ws1.title = "สรุปรายพื้นที่ (5km & 10km)"
    ws2 = wb.create_sheet("รายละเอียด Sensor (≤ 10km)")
    ws3 = wb.create_sheet(f"Sensor ภาคเหนือ ({total_northern})")

    font_name = "TH Sarabun New"
    font_title = Font(name=font_name, size=20, bold=True, color="1E3A8A")
    font_sub = Font(name=font_name, size=14, italic=True, color="475569")
    font_kpi_lbl = Font(name=font_name, size=14, bold=True, color="1E3A8A")
    font_kpi_val = Font(name=font_name, size=18, bold=True, color="0F172A")
    font_header = Font(name=font_name, size=15, bold=True, color="FFFFFF")
    font_body = Font(name=font_name, size=14, color="0F172A")
    font_bold = Font(name=font_name, size=14, bold=True, color="0F172A")
    font_ok = Font(name=font_name, size=14, bold=True, color="166534")
    font_zero = Font(name=font_name, size=14, bold=True, color="991B1B")

    fill_header = PatternFill("solid", fgColor="1E40AF")
    fill_kpi = PatternFill("solid", fgColor="EFF6FF")
    fill_total = PatternFill("solid", fgColor="DBEAFE")
    fill_zebra = PatternFill("solid", fgColor="F8FAFC")
    fill_ok = PatternFill("solid", fgColor="DCFCE7")
    fill_zero = PatternFill("solid", fgColor="FEE2E2")
    thin = Side(style="thin", color="CBD5E1")
    border = Border(left=thin, right=thin, top=thin, bottom=thin)

    ws1.merge_cells("A1:K1")
    ws1["A1"] = "สรุปจำนวนเครื่อง Sensor CCDC (DustBoy) ภายในรัศมี 5 กม. และ 10 กม. จากแต่ละพื้นที่"
    ws1["A1"].font = font_title
    ws1.row_dimensions[1].height = 34

    ws1.merge_cells("A2:K2")
    ws1["A2"] = "แหล่งข้อมูล: data/dustboy_stations.json (CMUCCDC Open API) | เกณฑ์คำนวณระยะทาง: Haversine (≤ 5.00 กม. และ ≤ 10.00 กม.)"
    ws1["A2"].font = font_sub
    ws1.row_dimensions[2].height = 24

    kpi_blocks = [
        ("A", "C", "จำนวน Sensor ทั้งหมดในฐานข้อมูล (เครื่อง)", total_all),
        ("D", "F", "จำนวน Sensor ในภาคเหนือ 9 จังหวัด (เครื่อง)", total_northern),
        ("G", "H", "รวม Sensor ในรัศมี ≤ 5 กม. (8 พื้นที่)", "=SUM(G7:G14)"),
        ("I", "K", "รวม Sensor ในรัศมี ≤ 10 กม. (8 พื้นที่)", "=SUM(H7:H14)"),
    ]
    ws1.row_dimensions[3].height = 24
    ws1.row_dimensions[4].height = 30
    for c1, c2, lbl, val in kpi_blocks:
        ws1.merge_cells(f"{c1}3:{c2}3")
        ws1.merge_cells(f"{c1}4:{c2}4")
        ws1[f"{c1}3"] = lbl
        ws1[f"{c1}4"] = val
        for r in (3, 4):
            for col_ord in range(
                openpyxl.utils.column_index_from_string(c1),
                openpyxl.utils.column_index_from_string(c2) + 1,
            ):
                cell = ws1.cell(row=r, column=col_ord)
                cell.fill = fill_kpi
                cell.border = border
                cell.font = font_kpi_lbl if r == 3 else font_kpi_val
                cell.alignment = Alignment(horizontal="center", vertical="center")
    ws1.row_dimensions[5].height = 10

    headers1 = [
        "ลำดับ", "รหัสพื้นที่", "ชื่อพื้นที่ / หน่วยงาน", "ประเภท", "ที่ตั้ง (ตำบล/อำเภอ/จังหวัด)",
        "พิกัดพื้นที่ (Lat, Lng)", "จำนวน Sensor (≤ 5 กม.)", "จำนวน Sensor (≤ 10 กม.)",
        "รายชื่อ Sensor ภายใน 5 กม.", "รายชื่อ Sensor ภายใน 10 กม.", "Sensor ที่ใกล้ที่สุด (อ้างอิง)",
    ]
    ws1.row_dimensions[6].height = 34
    for col_idx, h_text in enumerate(headers1, 1):
        cell = ws1.cell(row=6, column=col_idx, value=h_text)
        cell.font = font_header
        cell.fill = fill_header
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = border

    detail_rows = []
    for idx, s in enumerate(USER_SITES, 1):
        dists = sorted(
            [(haversine_km(s["lat"], s["lng"], lat, lon), st, lat, lon) for st, lat, lon in valid_stations],
            key=lambda x: x[0],
        )
        within5 = [x for x in dists if x[0] <= 5.0]
        within10 = [x for x in dists if x[0] <= 10.0]
        nearest_d, nearest_st, _, _ = dists[0]

        s5_str = "; ".join(f"{x[1]['dustboy_id']} {x[1]['dustboy_name'].strip()} ({x[0]:.2f} กม.)" for x in within5) if within5 else "-"
        s10_str = "; ".join(f"{x[1]['dustboy_id']} {x[1]['dustboy_name'].strip()} ({x[0]:.2f} กม.)" for x in within10) if within10 else "-"
        nearest_str = f"{nearest_st['dustboy_id']} {nearest_st['dustboy_name'].strip()} ({nearest_d:.2f} กม.)"

        r_num = 6 + idx
        vals = [
            idx, s["id"], s["name"], s.get("type", ""), s.get("desc", ""),
            f"{s['lat']:.4f}, {s['lng']:.4f}", len(within5), len(within10),
            s5_str, s10_str, nearest_str,
        ]
        for c_idx, val in enumerate(vals, 1):
            cell = ws1.cell(row=r_num, column=c_idx, value=val)
            cell.font = font_body
            cell.border = border
            if idx % 2 == 0:
                cell.fill = fill_zebra
            cell.alignment = Alignment(horizontal="center" if c_idx in (1, 4, 6, 7, 8) else "left", vertical="center", wrap_text=True)
        for c_idx, cnt in ((7, len(within5)), (8, len(within10))):
            c = ws1.cell(row=r_num, column=c_idx)
            c.font = font_ok if cnt > 0 else font_zero
            c.fill = fill_ok if cnt > 0 else fill_zero

        max_lines = max(1, math.ceil(len(s10_str) / 55), math.ceil(len(s5_str) / 42))
        ws1.row_dimensions[r_num].height = max(30, min(190, max_lines * 20))

        for d, st, lat, lon in within10:
            pid = str(st.get("province_id") or "").strip()
            prov = NORTHERN_PROVINCE_BY_ID.get(pid, f"province_id={pid}" if pid else "-")
            band = "≤ 5 กม." if d <= 5.0 else "5.01 – 10 กม."
            detail_rows.append((s["id"], s["name"], band, st.get("id"), st.get("dustboy_id"), st["dustboy_name"].strip(), prov, lat, lon, round(d, 2), st.get("pm25"), st.get("temp")))

    tot_row = 6 + len(USER_SITES) + 1
    ws1.cell(row=tot_row, column=1, value="รวมทั้งหมด (8 พื้นที่)")
    ws1.merge_cells(start_row=tot_row, start_column=1, end_row=tot_row, end_column=6)
    ws1.cell(row=tot_row, column=7, value=f"=SUM(G7:G{tot_row - 1})")
    ws1.cell(row=tot_row, column=8, value=f"=SUM(H7:H{tot_row - 1})")
    ws1.cell(row=tot_row, column=9, value=f'=COUNTIF(G7:G{tot_row - 1},">0")&" / 8 พื้นที่ที่พบใน 5 กม."')
    ws1.cell(row=tot_row, column=10, value=f'=COUNTIF(H7:H{tot_row - 1},">0")&" / 8 พื้นที่ที่พบใน 10 กม."')
    ws1.row_dimensions[tot_row].height = 30
    for c_idx in range(1, len(headers1) + 1):
        cell = ws1.cell(row=tot_row, column=c_idx)
        cell.font = font_bold
        cell.fill = fill_total
        cell.border = border
        cell.alignment = Alignment(horizontal="center" if c_idx in (7, 8) else "right" if c_idx <= 6 else "left", vertical="center")

    for i, w in enumerate([8, 16, 36, 14, 28, 20, 20, 20, 48, 60, 46], 1):
        ws1.column_dimensions[get_column_letter(i)].width = w
    ws1.freeze_panes = "A7"

    ws2.merge_cells("A1:M1")
    ws2["A1"] = "รายละเอียดเครื่อง Sensor CCDC ที่อยู่ในรัศมีไม่เกิน 10 กม. (จาก data/dustboy_stations.json)"
    ws2["A1"].font = font_title
    ws2.row_dimensions[1].height = 32
    headers2 = ["ลำดับ", "รหัสพื้นที่", "ชื่อพื้นที่ / หน่วยงาน", "ช่วงรัศมี", "Station ID", "DustBoy ID", "ชื่อสถานี CCDC", "จังหวัด", "Latitude", "Longitude", "ระยะห่าง (กม.)", "PM2.5 ล่าสุด", "อุณหภูมิ (°C)"]
    ws2.row_dimensions[2].height = 28
    for c_idx, h_text in enumerate(headers2, 1):
        cell = ws2.cell(row=2, column=c_idx, value=h_text)
        cell.font = font_header
        cell.fill = fill_header
        cell.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        cell.border = border

    for i, row in enumerate(detail_rows, 1):
        r_num = 2 + i
        ws2.row_dimensions[r_num].height = 25
        for c_idx, val in enumerate([i, *row], 1):
            cell = ws2.cell(row=r_num, column=c_idx, value=val)
            cell.font = font_body
            cell.border = border
            if i % 2 == 0:
                cell.fill = fill_zebra
            cell.alignment = Alignment(horizontal="center" if c_idx in (1, 4, 5, 6, 9, 10, 11, 12, 13) else "left", vertical="center", wrap_text=True)
        if row[2] == "≤ 5 กม.":
            ws2.cell(row=r_num, column=4).font = font_ok
            ws2.cell(row=r_num, column=4).fill = fill_ok
        ws2.cell(row=r_num, column=11).number_format = "0.00"
    for i, w in enumerate([8, 16, 34, 16, 12, 16, 44, 22, 15, 15, 16, 14, 14], 1):
        ws2.column_dimensions[get_column_letter(i)].width = w
    ws2.freeze_panes = "A3"

    ws3.merge_cells("A1:F1")
    ws3["A1"] = f"สรุปจำนวน Sensor CCDC ทั้งหมด ({total_all} เครื่อง) และภาคเหนือ 9 จังหวัด ({total_northern} เครื่อง)"
    ws3["A1"].font = font_title
    ws3.row_dimensions[1].height = 32
    ws3.row_dimensions[2].height = 28
    for c_idx, h_text in enumerate(["ลำดับ", "จังหวัด (ภาคเหนือ 9 จังหวัด)", "จำนวน Sensor (เครื่อง)", "สัดส่วนจากทั้งหมด (%)"], 1):
        cell = ws3.cell(row=2, column=c_idx, value=h_text)
        cell.font = font_header
        cell.fill = fill_header
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = border

    for p_idx, prov in enumerate(northern_provinces, 1):
        r_num = 2 + p_idx
        ws3.row_dimensions[r_num].height = 24
        ws3.cell(row=r_num, column=1, value=p_idx)
        ws3.cell(row=r_num, column=2, value=prov)
        ws3.cell(row=r_num, column=3, value=prov_counts[prov])
        ws3.cell(row=r_num, column=4, value=f"=C{r_num}/{total_all}")
        for c_idx in range(1, 5):
            cell = ws3.cell(row=r_num, column=c_idx)
            cell.font = font_body
            cell.border = border
            if p_idx % 2 == 0:
                cell.fill = fill_zebra
            cell.alignment = Alignment(horizontal="left" if c_idx == 2 else "center", vertical="center")
        ws3.cell(row=r_num, column=4).number_format = "0.0%"

    tot3 = 2 + len(northern_provinces) + 1
    ws3.row_dimensions[tot3].height = 28
    ws3.cell(row=tot3, column=1, value="รวมภาคเหนือ (9 จังหวัด)")
    ws3.merge_cells(start_row=tot3, start_column=1, end_row=tot3, end_column=2)
    ws3.cell(row=tot3, column=3, value=f"=SUM(C3:C{tot3 - 1})")
    ws3.cell(row=tot3, column=4, value=f"=SUM(D3:D{tot3 - 1})")
    for c_idx in range(1, 5):
        cell = ws3.cell(row=tot3, column=c_idx)
        cell.font = font_bold
        cell.fill = fill_total
        cell.border = border
        cell.alignment = Alignment(horizontal="right" if c_idx <= 2 else "center", vertical="center")
    ws3.cell(row=tot3, column=4).number_format = "0.0%"

    ws3.merge_cells("A14:F14")
    ws3["A14"] = f"รายชื่อสถานี CCDC ทั้งหมด ({total_all} สถานี จาก data/dustboy_stations.json)"
    ws3["A14"].font = font_title
    ws3.row_dimensions[14].height = 30
    ws3.row_dimensions[15].height = 26
    for c_idx, h_text in enumerate(["ลำดับ", "Station ID", "DustBoy ID", "ชื่อสถานี CCDC", "Province ID", "พิกัด (Lat, Lon)"], 1):
        cell = ws3.cell(row=15, column=c_idx, value=h_text)
        cell.font = font_header
        cell.fill = fill_header
        cell.alignment = Alignment(horizontal="center", vertical="center")
        cell.border = border

    for i, (st, lat, lon) in enumerate(valid_stations, 1):
        r_num = 15 + i
        ws3.row_dimensions[r_num].height = 23
        pid = str(st.get("province_id") or "")
        prov_lbl = NORTHERN_PROVINCE_BY_ID.get(pid, pid)
        for c_idx, val in enumerate([i, st.get("id"), st.get("dustboy_id"), st["dustboy_name"].strip(), prov_lbl, f"{lat}, {lon}"], 1):
            cell = ws3.cell(row=r_num, column=c_idx, value=val)
            cell.font = font_body
            cell.border = border
            if i % 2 == 0:
                cell.fill = fill_zebra
            cell.alignment = Alignment(horizontal="left" if c_idx == 4 else "center", vertical="center")

    for i, w in enumerate([10, 24, 24, 48, 22, 28], 1):
        ws3.column_dimensions[get_column_letter(i)].width = w

    wb.save(out_path)
    print(f"Saved Excel summary: {out_path.name} (all={total_all}, northern={total_northern}, <=10km matches={len(detail_rows)})")


if __name__ == "__main__":
    if "--excel-only" in sys.argv[1:]:
        cached = json.loads((DATA_DIR / "dustboy_stations.json").read_text(encoding="utf-8"))
        export_sensor_summary_excel(cached)
    else:
        main()
