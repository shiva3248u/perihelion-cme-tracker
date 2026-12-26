import os
import time
import argparse
from datetime import datetime, timedelta, timezone
import requests

HV_BASE = "https://api.helioviewer.org/v2"

SOURCES = {
    "AIA_193": 11,     
    "AIA_304": 13,     
    "LASCO_C2": 4,    
    "LASCO_C3": 5,     
    "COR2_A": 29,      
}


def fetch_sequence(
    event_name: str,
    start_utc: str,
    end_utc: str,
    instruments: list[str] = ["AIA_193", "LASCO_C2", "LASCO_C3"],
    step_minutes: int = 12,
    out_root: str = "images",
) -> dict[str, list[str]]:
    
    t_start = datetime.strptime(start_utc, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    t_end = datetime.strptime(end_utc, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)

    saved_files: dict[str, list[str]] = {}

    for inst in instruments:
        source_id = SOURCES[inst]
        out_dir = os.path.join(out_root, event_name, inst)
        os.makedirs(out_dir, exist_ok=True)
        seen_ids: set[int] = set()
        inst_files: list[str] = []

        print(f"\n[{event_name} | {inst}] Scanning {start_utc} -> {end_utc} (step={step_minutes}m)")
        cur = t_start
        while cur <= t_end:
            date_iso = cur.strftime("%Y-%m-%dT%H:%M:%SZ")
            meta_resp = requests.get(
                f"{HV_BASE}/getClosestImage/",
                params={"date": date_iso, "sourceId": source_id},
                timeout=30,
            )
            meta_resp.raise_for_status()
            meta = meta_resp.json()
            img_id = meta.get("id")
            actual_date = meta.get("date")  # e.g., '2024-05-09 09:24:05'

            if img_id and img_id not in seen_ids and actual_date:
                seen_ids.add(img_id)
                safe_ts = actual_date.replace(" ", "T").replace(":", "-")
                fname = f"{inst}_{safe_ts}_id{img_id}.jp2"
                fpath = os.path.join(out_dir, fname)

                if os.path.exists(fpath) and os.path.getsize(fpath) > 0:
                    print(f"  [cached] {fname}")
                else:
                    img_resp = requests.get(
                        f"{HV_BASE}/getJP2Image/",
                        params={"date": actual_date.replace(" ", "T") + "Z", "sourceId": source_id},
                        timeout=60,
                    )
                    img_resp.raise_for_status()
                    with open(fpath, "wb") as f:
                        f.write(img_resp.content)
                    print(f"  [saved]  {fname}")
                    time.sleep(0.25)

                inst_files.append(fpath)

            cur += timedelta(minutes=step_minutes)

        saved_files[inst] = sorted(inst_files)
    return saved_files


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Fetch solar eruption JP2 images from Helioviewer.")
    parser.add_argument("--event", required=True, help="Folder label, e.g., 2024-05-09_adopted")
    parser.add_argument("--start", required=True, help="Start UTC, e.g., 2024-05-09T08:00:00Z")
    parser.add_argument("--end", required=True, help="End UTC, e.g., 2024-05-09T15:00:00Z")
    parser.add_argument("--step", type=int, default=15, help="Polling cadence in minutes")
    parser.add_argument(
        "--instruments",
        nargs="+",
        default=["AIA_193", "LASCO_C2", "LASCO_C3"],
        choices=list(SOURCES.keys()),
    )
    args = parser.parse_args()
    fetch_sequence(args.event, args.start, args.end, args.instruments, args.step)