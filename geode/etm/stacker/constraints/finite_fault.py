"""
The fault plane of an event's USGS finite-fault model, when ComCat has one.

The stack's own plane selection (FaultGeometry.determine_plane) rests on finite-fault
effects that mostly stations near the rupture see. Far from the fault both nodal planes
give the same double-couple displacement, so with far-field stations the choice is weak
(Pedernales: weighted misfit 0.52 against 0.57). The USGS finite-fault inversion has
already made that choice from seismic waveforms. On the Ecuador stack it agreed with the
station fit for us20005j32, us60003sc0 and us7000fxq2, and disagreed for us2000jlfv (the
fit picked the shallow plane, the model the steep one) and usp000e09h (one station, so
plane 0 by default).

The product is the ComCat detail feed's 'finite-fault' entry, the same feed
com/UpdateEarthquakes.py reads moment tensors from; the first entry is the preferred
version. Its basic_inversion.param lists every subfault with its strike, dip, rake and
moment. The moment-weighted strike and dip identify which of the catalogue's two nodal
planes the model ruptured; the catalogue's own values for that plane stay in use, so the
geometry and the beachball do not change, only which plane is the fault.

One HTTP request for the event, one more when it has a model. Answers are cached for the
session, and the first network failure stops further queries, so an offline build costs
one timeout rather than one per event.
"""

import logging
from typing import Dict, Optional, Tuple

import numpy as np

logger = logging.getLogger(__name__)

COMCAT_DETAIL_URL = 'https://earthquake.usgs.gov/earthquakes/feed/v1.0/detail/%s.geojson'
TIMEOUT = 20

# event id -> (strike, dip, rake) of the model, or None when the event has no model
_cache: Dict[str, Optional[Tuple[float, float, float]]] = {}
_offline = False


def _get(url: str):
    import requests
    r = requests.get(url, timeout=TIMEOUT)
    r.raise_for_status()
    return r


def parse_basic_inversion(text: str) -> Optional[Tuple[float, float, float]]:
    """Moment-weighted (strike, dip, rake) [deg] of a basic_inversion.param. Subfault rows
    have 11 columns (lat lon depth slip rake strike dip t_rup t_ris t_fal mo); comments
    and the 3-column segment boundaries are skipped. Strike and rake are averaged as
    angles. None when the file holds no subfault."""
    rows = []
    for line in text.splitlines():
        parts = line.split()
        if line.lstrip().startswith('#') or len(parts) < 11:
            continue
        try:
            rows.append([float(p) for p in parts[:11]])
        except ValueError:
            continue
    if not rows:
        return None
    a = np.array(rows)
    w = a[:, 10] / a[:, 10].sum()

    def circular(deg):
        return float(np.degrees(np.angle(np.sum(w * np.exp(1j * np.radians(deg))))) % 360)

    return circular(a[:, 5]), float(np.sum(w * a[:, 6])), circular(a[:, 4])


def model_plane(event_id: str) -> Optional[Tuple[float, float, float]]:
    """(strike, dip, rake) of the event's preferred USGS finite-fault model, or None when
    it has none or ComCat cannot be reached."""
    global _offline
    if event_id in _cache:
        return _cache[event_id]
    if _offline:
        return None
    import requests
    try:
        products = _get(COMCAT_DETAIL_URL % event_id).json()['properties'].get('products', {})
        models = products.get('finite-fault', [])
        plane = None
        if models:
            contents = models[0].get('contents', {})
            if 'basic_inversion.param' in contents:
                plane = parse_basic_inversion(_get(contents['basic_inversion.param']['url']).text)
    except requests.exceptions.HTTPError as e:
        # ComCat answered (unknown id, missing file): this event only. Caught before
        # OSError, which every requests exception derives from.
        logger.warning(f'no usable USGS finite-fault model for {event_id} ({e})')
        plane = None
    except (requests.exceptions.ConnectionError, requests.exceptions.Timeout, OSError) as e:
        # ComCat unreachable: every other event would wait for the same timeout
        logger.warning(f'USGS finite-fault query for {event_id} failed ({e}); '
                       f'not querying again this session')
        _offline = True
        return None
    except Exception as e:
        # ComCat answered, but not with a usable model for this event (unknown id, a
        # malformed product): this event falls back to the station fit, the rest go on
        logger.warning(f'no usable USGS finite-fault model for {event_id} ({e})')
        plane = None
    _cache[event_id] = plane
    return plane


def _normal(strike: float, dip: float) -> np.ndarray:
    """Upward unit normal of a plane (east, north, up). The plane dips to the right of its
    strike, so the normal leans that way: strike 0, dip 30 gives (sin 30, 0, cos 30)."""
    s, d = np.radians(strike), np.radians(dip)
    return np.array([np.sin(d) * np.cos(s), -np.sin(d) * np.sin(s), np.cos(d)])


def matching_plane(strikes, dips, plane: Tuple[float, float, float]) -> Tuple[int, float]:
    """Which of the catalogue's two nodal planes the model's plane is, and the angle
    between them [deg]. Compared through the plane normals, so a strike near 0/360 or a
    near-vertical dip is not mistaken for a different plane."""
    n = _normal(plane[0], plane[1])
    angles = [float(np.degrees(np.arccos(min(1.0, abs(float(n @ _normal(s, d)))))))
              for s, d in zip(strikes, dips)]
    k = int(np.argmin(angles))
    return k, angles[k]
