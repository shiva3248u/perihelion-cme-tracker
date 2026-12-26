import re
import xml.etree.ElementTree as ET
import numpy as np
from PIL import Image
import sunpy.map

try:
    from sunpy.io._jp2 import get_header as _sunpy_jp2_header
except ImportError:
    _sunpy_jp2_header = None


def _parse_val(text: str | None):
    if text is None:
        return ""
    s = text.strip()
    if not s or s.lower() in ("nan", "inf", "-inf"):
        return s
    for cast in (int, float):
        try:
            return cast(s)
        except ValueError:
            pass
    return s


def read_jp2_map(filepath: str) -> sunpy.map.GenericMap:
    header = None
    if _sunpy_jp2_header is not None:
        try:
            header = _sunpy_jp2_header(filepath)[0]
        except Exception:
            header = None

    if header is None:
        with open(filepath, "rb") as f:
            raw = f.read()
        match = re.search(rb"<fits>.*?</fits>", raw, flags=re.DOTALL)
        if not match:
            raise ValueError(f"No embedded <fits> metadata found in {filepath}")
        root = ET.fromstring(match.group(0))
        header = {elem.tag: _parse_val(elem.text) for elem in root}

    with Image.open(filepath) as im:
        data = np.asarray(im)
    if data.ndim == 3:
        data = data[..., 0]

    smap = sunpy.map.Map(data[::-1], header)
    if not isinstance(smap, sunpy.map.GenericMap):
        raise TypeError(f"Expected a GenericMap from {filepath}, got {type(smap).__name__}")
    return smap
