# Perihelion CME Tracker

**Chasing Solar Storms: CME Tracking & Forecasting**  
*Perihelion Winter Projects Initiative — Equinox (IIT Guwahati) × APC (IIT Patna)*

An end-to-end solar physics pipeline for fetching, auditing, visualizing, and measuring Coronal Mass Ejections (CMEs) using NASA DONKI, SOHO/LASCO CDAW, and Helioviewer API v2 imagery.

---

## Adopted Storm

| Parameter | Value |
| :--- | :--- |
| **DONKI Event ID** | `2024-05-09T09:24:00-CME-001` |
| **First LASCO C2 Appearance** | `2024-05-09 09:24:05 UTC` |
| **Source Region & Flare** | NOAA AR 13664 (`S20W26`) · X2.2 Flare (~08:45 UTC onset, ~09:13 UTC peak) |
| **CDAW Speed & Width** | `1,280 km/s` · `360°` Full Halo (`MPA 239°`) |
| **Baseline Transit Estimate** | `32.55 h` ($1\text{ AU} \approx 1.5 \times 10^8\text{ km}$ at `1,280 km/s`) |
| **Module 3 Measured Speed** | **`1,124.7 ± 98.3 km/s`** (`PA 240°`, 3 trials, `ddof=1` — carried into Week 3) |

---

## Repository Structure

```text
perihelion-cme-tracker/
├── pipeline.py              # Module 2
├── app.py                   # Module 2
├── audit.ipynb              # Module 2
├── fetch_images.py          # Module 3
├── loadjp2.py               # Module 3
├── viewer_app.py            # Module 3
├── measurecme.py            # Module 3
├── measurement_study.ipynb  # Module 3
├── data/                    # Cleaned DONKI CSVs, frame picks & study summary CSV
├── figures/                 # Audit plots, height time fits & arrival time histograms
├── .gitignore               # Excludes api_key.txt, .env, *.db, and cached images/*.jp2
└── README.md
```

---


## Module 1 — Meet the Sun
- **Fundamentals:** Distinguished CMEs (magnetized plasma clouds, 15 h to several days to 1 AU) from solar flares (EM radiation, ~8 min to Earth) and documented terrestrial impacts (power-grid GICs, satellite/GPS/HF-radio disruption).
- **Case Studies:** Analyzed the July 23, 2012 Carrington-class near miss (STEREO-A), 360° halo projection geometry, and verified `2024-05-09T09:24:00-CME-001` via raw `/DONKI/CME` API queries.
- **Transit Estimate:** Computed the constant-speed 1 AU baseline transit time of **32.55 hours** for the adopted storm (`1,280 km/s`).

---

## Module 2 — Meet the Storms

### 1. Data Pipeline (`pipeline.py`)
Fetches `/DONKI/CME` and `/DONKI/CMEAnalysis` in 30-day chunks with rate-limit backoff, resolves one-to-many analyses via `isMostAccurate == True`, converts sentinels (`None`, `-999`, `0 km/s`) strictly to `NaN`, deduplicates on `event_id`, and exports to `data/` (CSV) and SQLite.
```bash
python pipeline.py
```

### 2. Searchable CME Catalogue (`app.py`)
Streamlit explorer with date/ID search, speed/width/halo filters (preserving missing rows on toggle), live SOHO/LASCO CDAW ±2 h cross-matching, Storm Cards with completeness scores, and a Top-5 Similar Storms finder.
```bash
streamlit run app.py
```

### 3. Data Quality Audit (`audit.ipynb`)
Audits full-year **2024** (Cycle 25 max) vs. **2019** (solar min) and the **1996–present** CDAW record. Open in VS Code/Jupyter and run **Restart & Run All**.
- **Key Findings:** `acceleration` is 100% missing in DONKI (constant-speed operational fits); `source_location` is the next most incomplete (far-side/stealth CMEs). Speeds are right-skewed with a rare >1,500 km/s tail. DONKI vs. CDAW scatter reflects 3D deprojection vs. 2D sky-plane geometry.
- **Limitation:** Angular width (`half_angle`) and derived halo labels are sensitive to viewing-geometry broadening and 10°–20° analyst subjectivity.

---

## Module 3 — See the Eruption

### 1. Fetch Solar Imagery (`fetch_images.py` + `loadjp2.py`)
Downloads deduplicated SDO/AIA 193 Å and SOHO/LASCO C2/C3 JP2 sequences from Helioviewer API v2 into `images/` (gitignored). `loadjp2.py` loads JP2 pixels via Pillow while preserving embedded FITS/WCS headers as SunPy Maps.
```bash
python fetch_images.py --event 2024-05-09_adopted --start 2024-05-09T08:00:00Z --end 2024-05-09T15:00:00Z --step 15
python fetch_images.py --event 2024-01-11_mod --start 2024-01-11T05:15:00Z --end 2024-01-11T13:30:00Z --step 20 --instruments LASCO_C2 LASCO_C3
python fetch_images.py --event 2024-01-06_slow --start 2024-01-06T16:45:00Z --end 2024-01-07T03:00:00Z --step 24 --instruments LASCO_C2 LASCO_C3
```

### 2. Eruption Viewer (`viewer_app.py`)
Interactive Streamlit viewer supporting single-instrument timelines, side-by-side Raw / Running-Difference / Base-Difference views, and a synchronized multi-instrument UTC panel.
```bash
streamlit run viewer_app.py
```

### 3. CME Leading-Edge Measurement (`measurecme.py`)
Displays running-difference C2/C3 frames with a locked Position Angle guide ray, converts clicks to heliocentric distance ($R_\odot$) via SunPy WCS, logs picks to `data/measurements.csv`, and fits linear & quadratic height–time models.
```bash
python measurecme.py --event 2024-05-09_adopted --trial 1 --pa 240 --cdaw 1280
```

### 4. Measurement Study (`measurement_study.ipynb`)
3-CME × 3-trial repeatability study, CDAW comparison, and Monte Carlo arrival-time uncertainty propagation. Open and run **Restart & Run All**.
- **Adopted Storm (`2024-05-09_adopted`, PA 240°):** `1,124.7 ± 98.3 km/s` across 3 trials (`-12.1%` vs. CDAW `1,280 km/s`).
- **Key Findings:** Repeatability std (`98.3 km/s`) is ~3× larger than single-fit slope error (`33.3 km/s`), capturing observer boundary shifts. Quadratic acceleration flips sign across trials (`-28.8`, `+65.1`, `-6.3 m/s²`), confirming linear speed is the reliable metric. Under $t = d/v$, slow CMEs produce significantly wider middle-80% arrival-time windows than fast CMEs.