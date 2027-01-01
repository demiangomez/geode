"""Which ocean loading engine GeoDE uses, what it returns, and what GAMIT gets from the stored coefficients."""

import importlib.util
import os
import stat
import sys
from types import SimpleNamespace

import numpy as np
import pytest

from geode.gamit.gamit_session import GamitSession
from geode.otl import CONSTITUENTS, TideModel, coefficients, parse_blq
from geode.pyOptions import ReadOptions
from geode.tests.com_scripts import COM

XYZ = (1982889.4730, -4907823.6663, -3546446.5638)      # 34 S, 68 W
HARPOS = 'HARPOS Format version of 2002.12.12\n#\nS  IGM1       1982889.4730\n'


def load_script(name):
    spec = importlib.util.spec_from_file_location(name, COM / (name + '.py'))
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    return script


@pytest.fixture
def model(tmp_path):
    lat, lon = np.meshgrid(np.linspace(-90, 90, 91), np.arange(0, 360, 2.0), indexing='ij')
    z = np.cos(np.radians(lat)) * np.exp(1j * np.radians(lon))
    TideModel.build(tmp_path / 'model', 'TEST', {c: z * (i + 1) for i, c in enumerate(CONSTITUENTS)})
    return str(tmp_path / 'model')


@pytest.fixture
def grdtab(tmp_path, monkeypatch):
    """A stand-in for GAMIT's grdtab, which writes harpos.STNM in the folder it runs in."""
    monkeypatch.chdir(tmp_path)
    program, grid = tmp_path / 'grdtab', tmp_path / 'otl.grid'
    program.write_text('#!/bin/sh\n[ -f otl.grid ] || { echo no grid > GAMIT.fatal; exit; }\n'
                       '[ "$4" = fail ] && { echo bad station > GAMIT.fatal; exit; }\n'
                       "printf '%s' '" + HARPOS + "' > harpos.$4\n")
    program.chmod(program.stat().st_mode | stat.S_IXUSR)
    grid.touch()
    return {'grdtab': str(program), 'otlgrid': str(grid)}


def test_engine_selection(model, grdtab, tmp_path):
    native, neither = {'otl_path': model}, {'otl_path': str(tmp_path / 'none')}
    assert coefficients.select_engine(dict(native, **grdtab)) == 'native'
    assert coefficients.select_engine(dict(native, otl_engine='grdtab', **grdtab)) == 'grdtab'
    assert coefficients.fallback_notice(dict(native, otl_engine='grdtab', **grdtab)) == ''      # asked for, no notice
    # a configuration file from before the native engine, on a machine without the tide model
    assert coefficients.select_engine(dict(neither, **grdtab)) == 'grdtab'
    assert 'OceanLoading.py -download' in coefficients.fallback_notice(dict(neither, **grdtab))

    with pytest.raises(coefficients.OTLException, match='-download; grdtab and otlgrid of gnss_data.cfg not found'):
        coefficients.select_engine(neither)
    with pytest.raises(coefficients.OTLException, match='-download$'):
        coefficients.select_engine(dict(neither, otl_engine='native', **grdtab))
    with pytest.raises(coefficients.OTLException, match='must be one of'):
        coefficients.select_engine(dict(native, otl_engine='fes'))


def test_native_coefficients(model):
    text = coefficients.station_coefficients('igm1', *XYZ, {'otl_path': model})
    d = parse_blq(text)
    assert text.startswith('$$ Ocean loading displacement') and 'lon/lat:  -68.0000  -34.0000' in text
    assert np.abs(d[0]).max() > 1e-3
    np.testing.assert_allclose(d[1], 2 * d[0], atol=2e-4)


def test_grdtab_coefficients(grdtab, tmp_path):
    options = dict(grdtab, otl_engine='grdtab')
    assert coefficients.station_coefficients('igm1', *XYZ, options) == HARPOS
    with pytest.raises(coefficients.OTLException, match='bad station') as e:
        coefficients.station_coefficients('fail', *XYZ, options)
    assert e.value.event['EventType'] == 'error'        # ArchiveService stores it
    assert os.listdir(tmp_path / 'production' / 'otl_calc') == []


def test_old_configuration_file(tmp_path):
    """A gnss_data.cfg without the new options."""
    (tmp_path / 'gnss_data.cfg').write_text(
        '[archive]\npath=/a\nrepository=/r\nsp3=/s\nbrdc=/b\nsp3_ac=IGS\nsp3_cs=R03\nsp3_st=FIN\n'
        '[otl]\ngrdtab=/g/grdtab\notlgrid=/g/otl.grid\n[ppp]\nframes=IGS20,\nIGS20=1992_1,\natx=/x.atx\n')
    options = ReadOptions(str(tmp_path / 'gnss_data.cfg')).options
    assert (options['otl_engine'], options['otl_path'], options['grdtab']) == ('auto', None, '/g/grdtab')


def test_gamit_list(tmp_path, model):
    """otl.list has the stations with BLQ coefficients only, each with its own, in the columns GAMIT reads."""
    def station(alias, otl, lon=-68.0):
        return SimpleNamespace(StationAlias=alias, otl_H=otl, lat=-34.0, lon=lon)

    blq = coefficients.station_coefficients('igm1', *XYZ, {'otl_path': model})
    session = SimpleNamespace(pwd_tables=str(tmp_path), Config=SimpleNamespace(options={'otlmodel': 'FES2014b'}),
                              StationInstances=[station('old1', HARPOS), station('igm1', blq), station('old2', HARPOS),
                                                station('crlf', blq.replace('\n', '\r\n') + '\r\n  net_next', 10.0),
                                                station('new1', None)])
    GamitSession.create_otl_list(session)
    lines = (tmp_path / 'otl.list').read_text().splitlines()
    body = lines[lines.index('$$ END HEADER') + 2:]
    rows = blq.splitlines()[-7:-1]
    assert body[0] == '  IGM1'
    assert body[3] == '$$ IGM1                                 RADI TANG lon/lat:  292.0000  -34.0000'
    assert body[4:10] == rows
    assert all(len(row) == 78 and row[0] == ' ' for row in rows)
    assert body[10:12] == ['$$', '  CRLF']          # the name on its own line
    assert body[14] == '$$ CRLF                                 RADI TANG lon/lat:   10.0000  -34.0000'
    assert body[15:] == rows + ['$$', '$$ END TABLE']


def test_update_keeps_blq(model, monkeypatch, capsys):
    """OceanLoading.py -update replaces FES2004 and missing coefficients, not those of the OSO service."""
    script = load_script('OceanLoading')
    stored = {'old1': HARPOS, 'new1': None, 'oso1': '$$ Ocean loading displacement'}
    updates = {}

    class Cnn:
        def __init__(self, cfg):
            pass

        def query_float(self, sql, as_dict):
            code = sql.rsplit("'", 2)[1]
            return [{'lat': -34.0, 'lon': -68.0, 'height': 0.0, 'Harpos_coeff_otl': stored[code]}]

        def update(self, table, values, **key):
            updates[key['StationCode']] = values['Harpos_coeff_otl']

    monkeypatch.setattr('geode.dbConnection.Cnn', Cnn)
    monkeypatch.setattr(script, 'process_stnlist',
                        lambda cnn, _: [{'NetworkCode': 'tst', 'StationCode': s} for s in stored])
    monkeypatch.setattr(sys, 'argv', ['OceanLoading.py', '-model', model, '-stn', 'tst.all', '-update'])
    script.main()
    assert sorted(updates) == ['new1', 'old1']
    assert np.abs(parse_blq(updates['old1'])).max() > 1e-3
    assert '2 stations updated' in capsys.readouterr().out


def test_node_check(model, grdtab, tmp_path, monkeypatch):
    """A node passes with either engine, and is rejected only if it has none."""
    from geode import pyJobServer, pyRunWithRetry

    class Which:
        def __init__(self, *args):
            pass

        def run_shell(self):
            return '/bin/program', ''

    monkeypatch.setattr(pyRunWithRetry, 'RunCommand', Which)
    monkeypatch.setattr('geode.dbConnection.Cnn', lambda cfg: SimpleNamespace(
        query=lambda sql: SimpleNamespace(dictresult=lambda: [{}]), close=lambda: None))
    for f in ('ppp', 'gpsppp.stc', 'gpsppp.svb_gps_yrly', 'gpsppp.flt', 'gpsppp.met'):
        (tmp_path / f).touch()

    def check(otl):
        (tmp_path / 'gnss_data.cfg').write_text(
            '[archive]\npath=/a\nrepository=/r\nsp3=/s\nbrdc=/b\nsp3_ac=IGS\nsp3_cs=R03\nsp3_st=FIN\n[otl]\n'
            + ''.join('%s=%s\n' % o for o in otl.items())
            + '[ppp]\nframes=IGS20,\nIGS20=1992_1,\natx=/x.atx\nppp_path=%s\nppp_exe=%s/ppp\n' % (tmp_path, tmp_path))
        return pyJobServer.test_node(check_archive=False, check_atx=False)

    none = str(tmp_path / 'none')
    assert check({'otl_path': model}).endswith('Test passed!')
    assert 'Test passed! WARNING: ocean loading falls back to grdtab' in check(dict(grdtab, otl_path=none))
    rejected = check({'otl_path': none})
    assert 'Test passed!' not in rejected and 'OceanLoading.py -download' in rejected


def test_scan_archive_stores_coefficients(model, monkeypatch):
    """ScanArchive.py -otl, from the PPP coordinates to the UPDATE of the station."""
    script = load_script('ScanArchive')
    sql = []

    class Cnn:
        def __init__(self, cfg):
            pass

        def query(self, text):
            sql.append(text)
            row = {'cc': 1, 'NetworkCode': 'tst', 'StationCode': 'igm1', 'ObservationYear': 2010, 'ObservationDOY': 1}
            return SimpleNamespace(dictresult=lambda: [row])

    class Context:
        antOffset = 0
        x, y, z = XYZ

        def __init__(self, *args, **kwargs):
            pass

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def exec_ppp(self):
            pass

    options = {'otl_path': model}
    monkeypatch.setattr(script.dbConnection, 'Cnn', Cnn)
    monkeypatch.setattr(script.pyOptions, 'ReadOptions', lambda cfg: SimpleNamespace(
        options=options, archive_path='/a', sp3types=[], brdc_path='/b'))
    monkeypatch.setattr(script.pyArchiveStruct, 'RinexStruct', lambda cnn: SimpleNamespace(
        build_rinex_path=lambda *args: 'file'))
    monkeypatch.setattr(script.pyRinex, 'ReadRinex', Context)
    monkeypatch.setattr(script.pyPPP, 'RunPPP', Context)

    assert script.obtain_otl('tst', 'igm1') is None
    assert sql[-1].startswith('UPDATE stations')
    assert np.abs(parse_blq(sql[-1].split('"Harpos_coeff_otl" = \'')[1].split("'")[0])).max() > 1e-3

    options['otl_path'] = 'none'
    assert 'OceanLoading.py -download' in script.obtain_otl('tst', 'igm1')
