import argparse
import glob
import os
import numpy as np
import pandas as pd
import matplotlib.pyplot as plt
import astropy.units as u
from astropy.coordinates import SkyCoord
import sunpy.map
from loadjp2 import read_jp2_map
from scipy.ndimage import median_filter


RSUN_KM = 696_000.0  


def load_lasco_maps(event_dir: str) -> list[tuple[str, sunpy.map.GenericMap]]:
    records = []
    for inst in ("LASCO_C2", "LASCO_C3"):
        folder = os.path.join(event_dir, inst)
        for f in sorted(glob.glob(os.path.join(folder, "*.jp2"))):
            records.append((inst, read_jp2_map(f)))  
    records.sort(key=lambda pair: pair[1].date)
    return records


def pixel_to_solar_radii(smap: sunpy.map.GenericMap, x_pix: float, y_pix: float) -> tuple[float, float]:
    coord = smap.pixel_to_world(x_pix * u.pix, y_pix * u.pix)
    if not isinstance(coord, SkyCoord):
        raise TypeError(f"Expected SkyCoord, got {type(coord).__name__}")

    tx_q = getattr(coord, "Tx")
    ty_q = getattr(coord, "Ty")
    if not isinstance(tx_q, u.Quantity) or not isinstance(ty_q, u.Quantity):
        raise TypeError("Expected Helioprojective Tx/Ty Quantities on SkyCoord")

    tx = float(np.asarray(tx_q.to_value(u.arcsec), dtype=float).item())
    ty = float(np.asarray(ty_q.to_value(u.arcsec), dtype=float).item())
    r_arcsec = float(np.hypot(tx, ty))
    rsun_arcsec = float(np.asarray(smap.rsun_obs.to_value(u.arcsec), dtype=float).item())
    r_rsun = r_arcsec / rsun_arcsec
    pa_deg = float(np.degrees(np.arctan2(-tx, ty)) % 360.0)
    return r_rsun, pa_deg


def guide_ray_pixels(smap: sunpy.map.GenericMap, pa_deg: float, r_max_rsun: float = 28.0):
    rs = np.linspace(1.5, r_max_rsun, 200) * smap.rsun_obs.to(u.arcsec)
    theta = np.radians(pa_deg)
    ray = SkyCoord(-rs * np.sin(theta), rs * np.cos(theta), frame=smap.coordinate_frame)
    px = smap.world_to_pixel(ray)
    return px.x.value, px.y.value


def detect_front_semi_auto(
    smap: sunpy.map.GenericMap,
    diff_img: np.ndarray,
    pa_deg: float,
    r_min_rsun: float,
    r_max_rsun: float,
    sigma_thresh: float = 2.5,
) -> float:
    
    radii = np.linspace(r_min_rsun, r_max_rsun, 300)
    theta = np.radians(pa_deg)
    rs_arc = radii * smap.rsun_obs.to(u.arcsec)
    ray = SkyCoord(-rs_arc * np.sin(theta), rs_arc * np.cos(theta), frame=smap.coordinate_frame)
    px = smap.world_to_pixel(ray)
    xs = np.round(px.x.value).astype(int)
    ys = np.round(px.y.value).astype(int)

    h, w = diff_img.shape
    valid = (xs >= 0) & (xs < w) & (ys >= 0) & (ys < h)
    radii, xs, ys = radii[valid], xs[valid], ys[valid]
    profile = diff_img[ys, xs]

    tail = profile[int(0.8 * len(profile)):]
    threshold = np.median(tail) + sigma_thresh * np.std(tail)
    above = np.where(profile > threshold)[0]
    return float(radii[above[-1]]) if len(above) > 0 else np.nan


def fit_and_plot(
    df_trial: pd.DataFrame,
    event_name: str,
    trial: int,
    pa_deg: float,
    cdaw_speed: float | None = None,
    out_dir: str = "figures",
):
    os.makedirs(out_dir, exist_ok=True)
    times = pd.to_datetime(df_trial["timestamp_utc"], utc=True)
    t_sec = (times - times.iloc[0]).dt.total_seconds().to_numpy()
    t_hr = t_sec / 3600.0
    h_rsun = df_trial["height_rsun"].to_numpy()
    h_km = h_rsun * RSUN_KM

    lin_p, lin_cov = np.polyfit(t_sec, h_km, 1, cov=True)
    speed_kms = lin_p[0]
    speed_err_kms = np.sqrt(lin_cov[0, 0])
    lin_pred_rsun = np.polyval(lin_p, t_sec) / RSUN_KM
    lin_resid = h_rsun - lin_pred_rsun

    quad_p = np.polyfit(t_sec, h_km, 2) if len(t_sec) >= 4 else None
    accel_ms2 = (2.0 * quad_p[0] * 1000.0) if quad_p is not None else np.nan

    print("\n================ MEASUREMENT RESULT ================")
    print(f"Event: {event_name} | Trial: {trial} | PA: {pa_deg:.1f}° | Frames: {len(df_trial)}")
    print(f"Linear Speed:     {speed_kms:.1f} ± {speed_err_kms:.1f} km/s (single-fit 1σ)")
    if quad_p is not None:
        print(f"Implied Accel:    {accel_ms2:+.2f} m/s² (quadratic fit)")
    if cdaw_speed is not None:
        diff = speed_kms - cdaw_speed
        pct = (diff / cdaw_speed) * 100.0
        print(f"CDAW Mini-Game:   You measured {speed_kms:.0f} km/s. CDAW says {cdaw_speed:.0f} km/s "
              f"(diff: {diff:+.0f} km/s, {pct:+.1f}%).")
    print("====================================================\n")

    fig, (ax1, ax2) = plt.subplots(2, 1, figsize=(8, 7), sharex=True, gridspec_kw={"height_ratios": [2.2, 1]})
    for inst, grp in df_trial.groupby("instrument"):
        g_hr = (pd.to_datetime(grp["timestamp_utc"], utc=True) - times.iloc[0]).dt.total_seconds() / 3600.0
        ax1.scatter(g_hr, grp["height_rsun"], s=55, label=f"{inst} picks", zorder=4)

    t_grid_sec = np.linspace(0, t_sec.max(), 200)
    t_grid_hr = t_grid_sec / 3600.0
    ax1.plot(t_grid_hr, np.polyval(lin_p, t_grid_sec) / RSUN_KM, "k-", lw=2,
             label=f"Linear fit: {speed_kms:.0f} ± {speed_err_kms:.0f} km/s")
    if quad_p is not None:
        ax1.plot(t_grid_hr, np.polyval(quad_p, t_grid_sec) / RSUN_KM, "r--", lw=1.6,
                 label=f"Quadratic fit (a = {accel_ms2:+.1f} m/s²)")

    ax1.set_ylabel("Heliocentric Height ($R_\\odot$)")
    ax1.set_title(f"{event_name} — Trial {trial} (PA = {pa_deg:.0f}°)")
    ax1.grid(alpha=0.3)
    ax1.legend()

    ax2.axhline(0, color="gray", lw=1, ls=":")
    ax2.plot(t_hr, lin_resid, "ko-", label="Linear residuals")
    if quad_p is not None:
        quad_resid = h_rsun - (np.polyval(quad_p, t_sec) / RSUN_KM)
        ax2.plot(t_hr, quad_resid, "rs--", label="Quadratic residuals")
    ax2.set_xlabel("Time Since First Marked Frame (hours)")
    ax2.set_ylabel("Residual ($R_\\odot$)")
    ax2.grid(alpha=0.3)
    ax2.legend()

    out_path = os.path.join(out_dir, f"ht_{event_name}_trial{trial}_pa{int(pa_deg)}.png")
    plt.tight_layout()
    plt.savefig(out_path, dpi=150)
    plt.show()
    print(f"Saved plot -> {out_path}")


def run_interactive_session(event_name: str, trial: int, pa_deg: float, cdaw_speed: float | None, csv_path: str):
    event_dir = os.path.join("images", event_name)
    records = load_lasco_maps(event_dir)
    if not records:
        raise FileNotFoundError(f"No LASCO JP2 files found under {event_dir}")

    prev_by_inst: dict[str, np.ndarray] = {}
    picks = []

    print("Controls: LEFT-CLICK leading edge along the yellow ray | RIGHT-CLICK or press 's' to skip frame | 'q' to finish.")

    for idx, (inst, smap) in enumerate(records):
        curr = np.asarray(smap.data, dtype=np.float32)
        prev = prev_by_inst.get(inst)
        prev_by_inst[inst] = curr
        if prev is None:
            continue  
        diff_img = curr - prev
        lim = max(np.percentile(np.abs(diff_img), 98), 10.0)
        rx, ry = guide_ray_pixels(smap, pa_deg, r_max_rsun=6.2 if inst == "LASCO_C2" else 28.0)

        disp_img = median_filter(diff_img, size=3)
        lim = max(float(np.percentile(np.abs(disp_img), 97)), 15.0)
        rx, ry = guide_ray_pixels(smap, pa_deg, r_max_rsun=6.2 if inst == "LASCO_C2" else 28.0)

        fig, ax = plt.subplots(figsize=(7.5, 7.5))
        ax.imshow(disp_img, origin="lower", cmap="gray", vmin=-lim, vmax=lim)
        ax.plot(rx, ry, color="yellow", ls="--", lw=1.2, alpha=0.85, label=f"PA = {pa_deg:.0f}° guide")
        ax.set_xlim(0, disp_img.shape[1])
        ax.set_ylim(0, disp_img.shape[0])
        ax.set_title(
            f"[{idx+1}/{len(records)}] {inst} | {smap.date.isot[:19]} UTC\n"
            f"Left-click leading edge on yellow line | Right-click = skip | 'q' = finish",
            fontsize=10,
        )
        ax.legend(loc="upper right")

        clicked = {"pt": None, "quit": False}

        def on_click(ev):
            if ev.inaxes == ax and ev.button == 1:
                clicked["pt"] = (ev.xdata, ev.ydata)
                plt.close(fig)
            elif ev.button == 3:
                plt.close(fig)

        def on_key(ev):
            if ev.key == "q":
                clicked["quit"] = True
                plt.close(fig)
            elif ev.key == "s":
                plt.close(fig)

        fig.canvas.mpl_connect("button_press_event", on_click)
        fig.canvas.mpl_connect("key_press_event", on_key)
        plt.show()

        if clicked["quit"]:
            break
        if clicked["pt"] is not None:
            x_p, y_p = clicked["pt"]
            r_rsun, actual_pa = pixel_to_solar_radii(smap, x_p, y_p)
            auto_r = detect_front_semi_auto(
                smap, diff_img, pa_deg,
                r_min_rsun=2.2 if inst == "LASCO_C2" else 4.5,
                r_max_rsun=6.0 if inst == "LASCO_C2" else 25.0,
            )
            print(f"  Marked {inst} {smap.date.isot[:19]} -> {r_rsun:.2f} R_sun (auto: {auto_r:.2f} R_sun)")
            picks.append({
                "event_name": event_name,
                "trial": trial,
                "pa_deg": pa_deg,
                "instrument": inst,
                "timestamp_utc": smap.date.isot,
                "x_pix": round(x_p, 2),
                "y_pix": round(y_p, 2),
                "height_rsun": round(r_rsun, 4),
                "auto_height_rsun": round(auto_r, 4) if np.isfinite(auto_r) else np.nan,
                "actual_pa_deg": round(actual_pa, 2),
                "cdaw_speed_kms": cdaw_speed,
            })

    if len(picks) < 3:
        print("Need at least 3 marked frames to fit a line and estimate error.")
        return

    df_new = pd.DataFrame(picks)
    os.makedirs(os.path.dirname(csv_path), exist_ok=True)
    if os.path.exists(csv_path):
        df_old = pd.read_csv(csv_path)
        mask = ~(
            (df_old["event_name"] == event_name)
            & (df_old["trial"] == trial)
            & (df_old["pa_deg"] == pa_deg)
        )
        df_all = pd.concat([df_old[mask], df_new], ignore_index=True)
    else:
        df_all = df_new

    df_all.to_csv(csv_path, index=False)
    print(f"Saved {len(df_new)} picks -> {csv_path}")
    fit_and_plot(df_new, event_name, trial, pa_deg, cdaw_speed)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Interactive CME leading-edge measurement tool.")
    parser.add_argument("--event", required=True, help="Event folder inside images/")
    parser.add_argument("--trial", type=int, default=1, help="Trial number (1, 2, or 3)")
    parser.add_argument("--pa", type=float, required=True, help="Fixed Position Angle in degrees (0=N, 90=E, 180=S, 270=W)")
    parser.add_argument("--cdaw", type=float, default=None, help="CDAW linear speed (km/s) for comparison")
    parser.add_argument("--out", default="data/measurements.csv", help="Output CSV path")
    args = parser.parse_args()
    run_interactive_session(args.event, args.trial, args.pa, args.cdaw, args.out)

