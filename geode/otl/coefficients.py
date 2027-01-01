"""
Ocean loading coefficients of a station, as stored in stations."Harpos_coeff_otl" and read by PPP.

Two engines, chosen by otl_engine in the [otl] section of gnss_data.cfg:

- native: this package, with the tide model that OceanLoading.py -download installs. BLQ format.
- grdtab: GAMIT's program and its otl.grid (FES2004). HARPOS format. For installations that do not have
  the tide model yet.

The default, auto, takes native if the tide model is installed and grdtab otherwise.
"""

import os
import uuid
from functools import lru_cache

from .. import pyEvents
from .. import pyRunWithRetry
from ..Utils import ecef2lla, file_read_all
from .grids import OceanMask, TideModel
from .install import INSTALLED, OTLInstallError, check_model
from .loading import OceanTideLoading, format_blq

ENGINES = ('auto', 'native', 'grdtab')


class OTLException(Exception):
    def __init__(self, value):
        super().__init__(value)
        self.value = value
        self.event = pyEvents.Event(Description=value, EventType='error', module=type(self).__name__)

    def __str__(self):
        return str(self.value)


def model_path(options):
    return options.get('otl_path') or INSTALLED


def select_engine(options):
    """'native' or 'grdtab', whichever this machine will use. Raises OTLException if it cannot use any."""
    wanted = (options.get('otl_engine') or 'auto').strip().lower()
    if wanted not in ENGINES:
        raise OTLException('otl_engine = %s in gnss_data.cfg: it must be one of %s' % (wanted, ', '.join(ENGINES)))

    problems = []
    if wanted != 'grdtab':
        try:
            check_model(model_path(options))
            return 'native'
        except OTLInstallError:
            problems.append('there is no ocean tide model in %s: run OceanLoading.py -download' % model_path(options))
    if wanted != 'native':
        missing = [o for o in ('grdtab', 'otlgrid') if not os.path.isfile(options.get(o) or '')]
        if not missing:
            return 'grdtab'
        problems.append('%s of gnss_data.cfg not found' % ' and '.join(missing))
    raise OTLException('Cannot compute ocean loading coefficients: ' + '; '.join(problems))


def fallback_notice(options):
    """What to tell the user if grdtab is in use only because the tide model is not installed, '' otherwise."""
    if (options.get('otl_engine') or 'auto').strip().lower() == 'auto' and select_engine(options) == 'grdtab':
        return ('ocean loading falls back to grdtab (FES2004) because the FES2014b tide model is not installed: '
                'run OceanLoading.py -download')
    return ''


def station_coefficients(StationCode, x, y, z, options):
    """Text of the coefficients for a position in metres (ECEF). options is pyOptions.ReadOptions().options."""
    if select_engine(options) == 'grdtab':
        return _grdtab(StationCode, x, y, z, options['grdtab'], options['otlgrid'])

    lat, lon, h = (float(v[0]) for v in ecef2lla([x, y, z]))
    loading = _native(model_path(options))
    return format_blq(StationCode, lat, lon, h, loading.displacement(lat, lon), loading.tides.constituents,
                      loading.tides.name)


@lru_cache(maxsize=1)
def _native(path):
    return OceanTideLoading(TideModel(path), OceanMask())


def _grdtab(StationCode, x, y, z, grdtab, otlgrid):
    rootdir = os.path.join('production', 'otl_calc', str(uuid.uuid4()))
    os.makedirs(rootdir)
    try:
        os.symlink(otlgrid, os.path.join(rootdir, 'otl.grid'))
        _, err = pyRunWithRetry.RunCommand('%s %s %s %s %s' % (grdtab, x, y, z, StationCode), 5, rootdir).run_shell()
        if err:
            raise OTLException('grdtab returned an error: ' + err)

        harpos, fatal = os.path.join(rootdir, 'harpos.' + StationCode), os.path.join(rootdir, 'GAMIT.fatal')
        if not os.path.isfile(harpos):
            raise OTLException('grdtab returned an error:\n' + (file_read_all(fatal) if os.path.isfile(fatal)
                                                                else 'it did not write ' + harpos))
        return file_read_all(harpos)
    finally:
        for f in os.listdir(rootdir):
            os.remove(os.path.join(rootdir, f))
        os.rmdir(rootdir)
