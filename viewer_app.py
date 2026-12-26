import glob
import os
import numpy as np
import matplotlib.pyplot as plt
import streamlit as st
import sunpy.map
from typing import cast


st.set_page_config(page_title="Solar Eruption Viewer", layout="wide")
st.title("Module 3 — Solar Eruption Timeline & Difference Viewer")


@st.cache_resource(show_spinner="Loading SunPy maps...")
def load_maps(folder: str) -> list[sunpy.map.GenericMap]:
    files = sorted(glob.glob(os.path.join(folder, "*.jp2")))
    maps = [cast(sunpy.map.GenericMap, sunpy.map.Map(f)) for f in files]
    return sorted(maps, key=lambda m: m.date)

def diff_array(maps: list, idx: int, mode: str) -> np.ndarray:
    curr = maps[idx].data.astype(np.float32)
    if mode == "Raw":
        return curr
    if mode == "Running Difference":
        prev = maps[max(idx - 1, 0)].data.astype(np.float32)
        return curr - prev
    # Base Difference (subtract first pre-eruption frame)
    base = maps[0].data.astype(np.float32)
    return curr - base


def plot_frame(ax, smap, arr, mode: str, title_prefix: str):
    if mode == "Raw":
        vmin, vmax = np.percentile(arr, [1, 99.5])
        cmap = smap.cmap
    else:
        lim = max(np.percentile(np.abs(arr), 98), 10.0)
        vmin, vmax = -lim, lim
        cmap = "gray"
    ax.imshow(arr, origin="lower", cmap=cmap, vmin=vmin, vmax=vmax)
    ax.set_title(f"{title_prefix}\n{smap.date.isot[:19]} UTC", fontsize=10)
    ax.axis("off")


# --- Sidebar Selection ---
events = sorted([d for d in os.listdir("images") if os.path.isdir(os.path.join("images", d))]) if os.path.exists("images") else []
if not events:
    st.warning("No folders found in `images/`. Run `fetch_images.py` first.")
    st.stop()

event = st.sidebar.selectbox("Select Event", events)
view_mode = st.sidebar.radio(
    "View Mode",
    ["Single Instrument Timeline", "Running vs Base Difference (Enhanced)", "Synchronised Multi-Panel (Advanced)"],
)
inst_dirs = sorted(os.listdir(os.path.join("images", event)))

if view_mode == "Single Instrument Timeline":
    inst = st.sidebar.selectbox("Instrument", inst_dirs)
    diff_mode = st.sidebar.selectbox("Display", ["Raw", "Running Difference", "Base Difference"])
    maps = load_maps(os.path.join("images", event, inst))
    idx = st.slider("Frame Index", 0, len(maps) - 1, 0)
    fig, ax = plt.subplots(figsize=(6.5, 6.5))
    plot_frame(ax, maps[idx], diff_array(maps, idx, diff_mode), diff_mode, f"{inst} ({diff_mode})")
    st.pyplot(fig)
    plt.close(fig)

elif view_mode == "Running vs Base Difference (Enhanced)":
    inst = st.sidebar.selectbox("Instrument", [i for i in inst_dirs if "LASCO" in i or "COR2" in i] or inst_dirs)
    maps = load_maps(os.path.join("images", event, inst))
    idx = st.slider("Frame Index (frame 0 = pre-eruption base)", 1, len(maps) - 1, min(3, len(maps) - 1))
    fig, axes = plt.subplots(1, 3, figsize=(15, 5))
    plot_frame(axes[0], maps[idx], diff_array(maps, idx, "Raw"), "Raw", f"{inst} Raw")
    plot_frame(axes[1], maps[idx], diff_array(maps, idx, "Running Difference"), "Running Difference", "Running Diff (t - t-1)")
    plot_frame(axes[2], maps[idx], diff_array(maps, idx, "Base Difference"), "Base Difference", "Base Diff (t - t0)")
    plt.tight_layout()
    st.pyplot(fig)
    plt.close(fig)

else:  
    panels = [p for p in ["AIA_193", "LASCO_C2", "LASCO_C3", "COR2_A"] if p in inst_dirs]
    panel_maps = {p: load_maps(os.path.join("images", event, p)) for p in panels}
    all_times = sorted({m.date.unix for ms in panel_maps.values() for m in ms})
    diff_coronagraph = st.sidebar.checkbox("Use Running Difference for coronagraphs", value=True)

    t_idx = st.slider("Master UTC Timeline", 0, len(all_times) - 1, 0)
    target_unix = all_times[t_idx]

    fig, axes = plt.subplots(1, len(panels), figsize=(5 * len(panels), 5))
    if len(panels) == 1:
        axes = [axes]
    for ax, p in zip(axes, panels):
        ms = panel_maps[p]
        nearest_idx = int(np.argmin([abs(m.date.unix - target_unix) for m in ms]))
        mode = "Running Difference" if (diff_coronagraph and "AIA" not in p) else "Raw"
        plot_frame(ax, ms[nearest_idx], diff_array(ms, nearest_idx, mode), mode, p)
    plt.tight_layout()
    st.pyplot(fig)
    plt.close(fig)