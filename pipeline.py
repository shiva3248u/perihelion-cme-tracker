import os
import time
import sqlite3
from pathlib import Path
from datetime import datetime, timedelta
import numpy as np
import pandas as pd
import requests

BASE_URL = "https://api.nasa.gov/DONKI"
DB_PATH = "cme_catalogue.db"


def load_api_key(filepath: str = "api_key.txt") -> str:
    key_file = Path(filepath)
    if key_file.exists():
        key = key_file.read_text(encoding="utf-8").strip()
        if key:
            return key
    env_key = os.getenv("NASA_API_KEY")
    if env_key:
        return env_key.strip()
    raise FileNotFoundError(
        f"API key not found. Save your NASA key in '{filepath}' (and list it in .gitignore)."
    )


def _request_with_retry(endpoint: str, params: dict, max_retries: int = 5) -> list:
    url = f"{BASE_URL}/{endpoint}"
    headers = {"User-Agent": "perihelion-cme-tracker/1.0", "Connection": "close"}

    for attempt in range(max_retries):
        try:
            resp = requests.get(url, params=params, headers=headers, timeout=60)
        except requests.exceptions.RequestException as err:
            wait = 5 * (attempt + 1)
            print(f"[Network error: {err.__class__.__name__}] Retrying in {wait}s ({attempt + 1}/{max_retries})...")
            time.sleep(wait)
            continue

        if resp.status_code == 200:
            data = resp.json()
            return data if isinstance(data, list) else []
        if resp.status_code in (429, 500, 502, 503, 504):
            wait = 10 * (attempt + 1)
            print(f"[HTTP {resp.status_code}] Waiting {wait}s before retry ({attempt + 1}/{max_retries})...")
            time.sleep(wait)
        else:
            raise RuntimeError(f"DONKI API error {resp.status_code}: {resp.text[:200]}")

    raise RuntimeError(f"Failed to fetch {endpoint} after {max_retries} attempts.")


def _iter_date_chunks(start_date: str, end_date: str, chunk_days: int = 30):
    cur = datetime.strptime(start_date, "%Y-%m-%d")
    end = datetime.strptime(end_date, "%Y-%m-%d")
    while cur <= end:
        nxt = min(cur + timedelta(days=chunk_days - 1), end)
        yield cur.strftime("%Y-%m-%d"), nxt.strftime("%Y-%m-%d")
        cur = nxt + timedelta(days=1)


def _clean_numeric(val):
    if val is None or val == "" or val in (-999, -9999):
        return np.nan
    try:
        return float(val)
    except (ValueError, TypeError):
        return np.nan


def fetch_donki_cmes(
    start_date: str,
    end_date: str,
    api_key: str | None = None,
    chunk_days: int = 30,
) -> pd.DataFrame:
    key = api_key or load_api_key()
    cme_records, analysis_records = [], []

    for c_start, c_end in _iter_date_chunks(start_date, end_date, chunk_days):
        params = {"startDate": c_start, "endDate": c_end, "api_key": key}
        cme_records.extend(_request_with_retry("CME", params))
        analysis_records.extend(_request_with_retry("CMEAnalysis", params))
        time.sleep(0.5)

    analyses_by_id: dict[str, list] = {}
    for rec in analysis_records:
        cid = rec.get("associatedCMEID")
        if cid:
            analyses_by_id.setdefault(cid, []).append(rec)

    rows = []
    for cme in cme_records:
        event_id = cme.get("activityID")
        candidates = cme.get("cmeAnalyses") or analyses_by_id.get(event_id, [])

        chosen = None
        if candidates:
            accurate = [a for a in candidates if a.get("isMostAccurate") is True]
            chosen = accurate[-1] if accurate else candidates[-1]

        speed = _clean_numeric(chosen.get("speed")) if chosen else np.nan
        if speed == 0.0:
            speed = np.nan

        half_angle = _clean_numeric(chosen.get("halfAngle")) if chosen else np.nan
        if half_angle == 0.0:
            half_angle = np.nan

        rows.append({
            "event_id": event_id,
            "start_time": cme.get("startTime"),
            "speed": speed,
            "half_angle": half_angle,
            "angular_width": half_angle * 2.0 if pd.notna(half_angle) else np.nan,
            "latitude": _clean_numeric(chosen.get("latitude")) if chosen else np.nan,
            "longitude": _clean_numeric(chosen.get("longitude")) if chosen else np.nan,
            "source_location": cme.get("sourceLocation") or None,
            "cme_type": chosen.get("type") if chosen else None,
            "acceleration": np.nan,  # Not reported by DONKI
            "note": cme.get("note") or None,
            "data_source": "NASA DONKI",
        })

    df = pd.DataFrame(rows)
    if df.empty:
        return df

    df["start_time"] = pd.to_datetime(df["start_time"], utc=True, errors="coerce")
    df = df.drop_duplicates(subset=["event_id"], keep="last").sort_values("start_time").reset_index(drop=True)
    return df


def save_to_sqlite(df: pd.DataFrame, db_path: str = DB_PATH) -> None:
    if df.empty:
        return
    conn = sqlite3.connect(db_path)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS cmes (
            event_id TEXT PRIMARY KEY,
            start_time TEXT,
            speed REAL,
            half_angle REAL,
            angular_width REAL,
            latitude REAL,
            longitude REAL,
            source_location TEXT,
            cme_type TEXT,
            acceleration REAL,
            note TEXT,
            data_source TEXT
        )
    """)
    to_write = df.copy()
    to_write["start_time"] = to_write["start_time"].dt.strftime("%Y-%m-%dT%H:%M:%SZ")
    cols = list(to_write.columns)
    placeholders = ", ".join(["?"] * len(cols))
    sql = f"INSERT OR REPLACE INTO cmes ({', '.join(cols)}) VALUES ({placeholders})"
    conn.executemany(sql, to_write.where(pd.notna(to_write), None).values.tolist())
    conn.commit()
    conn.close()


if __name__ == "__main__":
    os.makedirs("data", exist_ok=True)
    start_date, end_date = "2024-05-01", "2024-05-31"
    df_month = fetch_donki_cmes(start_date, end_date)
    out_csv = f"data/donki_cmes_{start_date}_to_{end_date}.csv"
    df_month.to_csv(out_csv, index=False)
    save_to_sqlite(df_month)
    print(f"Fetched {len(df_month)} unique CMEs -> saved to {out_csv} and {DB_PATH}")
    print(df_month[["event_id", "start_time", "speed", "half_angle", "latitude", "longitude"]].head(10))