"""Scratch: the Okada annihilator restricted to slip along the event's catalogue rake on the
selected plane. Each patch's strike-slip and dip-slip columns become the single column
cos(rake) * strike-slip + sin(rake) * dip-slip (pyOkada's convention: B1 = cos, B2 = sin).
Patched into FaultGeometry in this process only; RAKE['on'] switches it."""
import numpy as np
from geode.etm.stacker.constraints.fault_geometry import FaultGeometry
RAKE = {'on': False}
_h, _v = FaultGeometry._compute_okada_horizontal, FaultGeometry._compute_okada_vertical

def _combine(self, D):
    if not RAKE['on']:
        return D
    plane = self.plane if self.plane is not None else 0
    r = np.deg2rad(float(self.event.rake[plane]))
    # columns 2i: dip-slip, 2i+1: strike-slip
    return np.cos(r) * D[:, 1::2] + np.sin(r) * D[:, 0::2]

def horizontal(self, *a, **k):
    return _combine(self, _h(self, *a, **k))

def vertical(self, *a, **k):
    return _combine(self, _v(self, *a, **k))

FaultGeometry._compute_okada_horizontal = horizontal
FaultGeometry._compute_okada_vertical = vertical
