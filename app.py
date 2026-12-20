import re
import numpy as np
import pandas as pd
import requests
import streamlit as st
from pipeline import fetch_donki_cmes

st.set_page_config(page_title="Perihelion CME Catalogue", layout="wide")
st.title("Chasing Solar Storms — Searchable CME Catalogue")

CORE_FIELDS = ["start_time", "speed", "half_angle", "latitude", "longitude", "source_location"]
HALO_WIDTH_DEG = 180.0          
PARTIAL_HALO_WIDTH_DEG = 120.0  


@st.cache_data(ttl=3600, show_spinner="Fetching NASA DONKI CMEs...")
def load_donki(start_date: str, end_date: str) -> pd.DataFrame:
    df = fetch_donki_cmes(start_date, end_date)
    if df.empty:
        return df

    def classify_halo(row):
        w = row["angular_width"]
        if pd.isna(w):
            return "Unknown"
        if w >= HALO_WIDTH_DEG:
            return "Halo"
        if w >= PARTIAL_HALO_WIDTH_DEG:
            return "Partial Halo"
        return "Non-Halo"

    df["halo_status"] = df.apply(classify_halo, axis=1)
    df["completeness_score"] = df[CORE_FIELDS].notna().mean(axis=1) * 100.0
    return df


@st.cache_data(ttl=86400, show_spinner="Fetching SOHO/LASCO CDAW Catalogue...")
def load_cdaw_universal() -> pd.DataFrame:
    url = "https://cdaw.gsfc.nasa.gov/CME_list/UNIVERSAL_ver2/text_ver/univ_all.txt"
    resp = requests.get(url, timeout=60)
    resp.raise_for_status()
    rows = []
    for line in resp.text.splitlines():
        if not re.match(r"^\d{4}/\d{2}/\d{2}", line.strip()):
            continue
        parts = line.split()
        if len(parts) < 8:
            continue
        dt_str = f"{parts[0]} {parts[1]}"
        cpa = parts[2]
        width_raw = parts[3].replace(">", "")
        speed_raw = parts[4]
        accel_raw = parts[7].rstrip("*")

        def _f(x):
            return np.nan if x.startswith("-") and set(x) == {"-"} else pd.to_numeric(x, errors="coerce")

        rows.append({
            "cdaw_time": pd.to_datetime(dt_str, format="%Y/%m/%d %H:%M:%S", utc=True, errors="coerce"),
            "cdaw_cpa": cpa,
            "cdaw_width": _f(width_raw),
            "cdaw_speed": _f(speed_raw),
            "cdaw_accel": _f(accel_raw),
        })
    return pd.DataFrame(rows).dropna(subset=["cdaw_time"]).sort_values("cdaw_time").reset_index(drop=True)


def match_donki_to_cdaw(donki_df: pd.DataFrame, cdaw_df: pd.DataFrame, tolerance_hours: float = 2.0) -> pd.DataFrame:
    merged = pd.merge_asof(
        donki_df.sort_values("start_time"),
        cdaw_df.sort_values("cdaw_time"),
        left_on="start_time",
        right_on="cdaw_time",
        direction="nearest",
        tolerance=pd.Timedelta(hours=tolerance_hours),
    )
    return merged


with st.sidebar:
    st.header("Data Range & Matching")
    start_str = st.text_input("Start Date (YYYY-MM-DD)", "2024-05-01")
    end_str = st.text_input("End Date (YYYY-MM-DD)", "2024-05-31")
    enable_cdaw = st.checkbox("Cross-match with CDAW LASCO", value=True)
    tol_hours = st.slider("Time-tolerance window (± hours)", 0.5, 4.0, 2.0, 0.5)

    st.header("Filters")
    id_query = st.text_input("Search Event ID (substring)", "")
    min_speed, max_speed = st.slider("Speed (km/s)", 0, 3500, (0, 3500))
    min_width, max_width = st.slider("Angular Width (deg)", 0, 360, (0, 360))
    halo_filter = st.multiselect("Halo Status", ["Halo", "Partial Halo", "Non-Halo", "Unknown"],
                                 default=["Halo", "Partial Halo", "Non-Halo", "Unknown"])
    include_missing = st.checkbox("Keep events with missing speed/width", value=True)

df = load_donki(start_str, end_str)
if df.empty:
    st.warning("No DONKI CME records found for this range.")
    st.stop()

if enable_cdaw:
    cdaw_df = load_cdaw_universal()
    df = match_donki_to_cdaw(df, cdaw_df, tolerance_hours=tol_hours)

mask = df["halo_status"].isin(halo_filter)
if id_query.strip():
    mask &= df["event_id"].str.contains(id_query.strip(), case=False, na=False)

speed_ok = df["speed"].between(min_speed, max_speed)
width_ok = df["angular_width"].between(min_width, max_width)
if include_missing:
    speed_ok |= df["speed"].isna()
    width_ok |= df["angular_width"].isna()

filtered = df[mask & speed_ok & width_ok].copy()

st.subheader(f"Matching Events: {len(filtered)} / {len(df)}")
display_cols = ["event_id", "start_time", "speed", "angular_width", "halo_status", "source_location", "completeness_score"]
if enable_cdaw:
    display_cols.append("cdaw_speed")
st.dataframe(filtered[display_cols], use_container_width=True)

if not filtered.empty:
    selected_id = st.selectbox("Inspect Storm Card (Event ID)", filtered["event_id"].tolist())
    row = filtered[filtered["event_id"] == selected_id].iloc[0]

    st.divider()
    st.subheader(f"Storm Card: {row['event_id']}")
    c1, c2, c3, c4, c5 = st.columns(5)
    c1.metric("DONKI Speed", f"{row['speed']:.0f} km/s" if pd.notna(row["speed"]) else "Missing")
    c2.metric("Angular Width", f"{row['angular_width']:.0f}°" if pd.notna(row["angular_width"]) else "Missing")
    c3.metric("Direction (Lat, Lon)",
              f"({row['latitude']:.0f}°, {row['longitude']:.0f}°)" if pd.notna(row["latitude"]) else "Missing")
    c4.metric("Source Location", row["source_location"] or "Missing")
    c5.metric("Completeness Score", f"{row['completeness_score']:.0f}%")

    missing_fields = [f for f in CORE_FIELDS + ["acceleration"] if pd.isna(row.get(f)) or row.get(f) is None]
    st.info(f"**Missing fields for this event:** {', '.join(missing_fields) if missing_fields else 'None'}")
    if enable_cdaw and pd.notna(row.get("cdaw_speed")):
        st.success(f"**Matched CDAW Event (±{tol_hours}h):** {row['cdaw_time']} | "
                   f"CDAW Linear Speed: {row['cdaw_speed']:.0f} km/s | Width: {row['cdaw_width']}°")
    if row["note"]:
        st.caption(f"Analyst Note: {row['note']}")

    feat_cols = ["speed", "angular_width", "latitude", "longitude"]
    if row[feat_cols].notna().all():
        candidates = df.dropna(subset=feat_cols).copy()
        candidates = candidates[candidates["event_id"] != selected_id]
        if not candidates.empty:
            stds = candidates[feat_cols].std().replace(0, 1.0)
            target = row[feat_cols].astype(float)
            dists = np.sqrt(((candidates[feat_cols] - target) / stds).pow(2).sum(axis=1))
            candidates["similarity_dist"] = dists
            st.markdown("**Top 5 Most Similar Storms (by Speed, Width, Lat, Lon):**")
            st.dataframe(
                candidates.nsmallest(5, "similarity_dist")[
                    ["event_id", "start_time", "speed", "angular_width", "latitude", "longitude", "similarity_dist"]
                ],
                use_container_width=True,
            )