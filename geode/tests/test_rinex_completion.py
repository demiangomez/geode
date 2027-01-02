"""Daily observation coverage in gnss_data.cfg and GAMIT station selection."""
from unittest.mock import Mock

import pytest

from geode import pyDate
from geode.gamit import station
from geode.pyOptions import ReadOptions


def options(tmp_path, value):
    cfg = tmp_path / 'gnss_data.cfg'
    line = '' if value is None else f'min_rinex_completion = {value}'
    cfg.write_text(f"""[archive]
repository = /tmp
sp3_ac = IGS
sp3_cs = R03
sp3_st = FIN
{line}
[otl]
[ppp]
frames = igs20
atx = igs20.atx
igs20 = 2020/01/01,2030/01/01
""")
    return ReadOptions(str(cfg))


@pytest.mark.parametrize('value', ['abc', 'nan', 'inf', '-0.1', '1.01'])
def test_invalid_completion(tmp_path, value):
    with pytest.raises(ValueError, match='min_rinex_completion'):
        options(tmp_path, value)


@pytest.mark.parametrize('value, days', [
    (None, [2, 3, 4]), (0.75, [3, 4]), (0, [1, 2, 3, 4]), (1, [4]),
])
def test_station_completion(tmp_path, monkeypatch, capsys, value, days):
    opts = options(tmp_path, value)
    threshold = 0.5 if value is None else value
    assert opts.min_rinex_completion == threshold
    cnn = Mock()
    cnn.query_float.return_value = [dict(Harpos_coeff_otl='', lat=0, lon=0, height=0,
                                         auto_x=6378137, auto_y=0, auto_z=0)]
    cnn.query.return_value.dictresult.return_value = [
        {'y': 2025, 'd': day, 'c': day / 4} for day in range(1, 5)
    ]
    for name in ('StationInfo', 'EtmConfig', 'EtmEngine'):
        monkeypatch.setattr(station, name, Mock())
    dates = [pyDate.Date(year=2025, doy=d) for d in (1, 4)]
    stn = station.Station(cnn, 'abc', 'test', dates, StationAlias='test',
                          min_rinex_completion=opts.min_rinex_completion)
    assert [d.doy for d in stn.good_rinex] == days
    assert [d.doy for d in stn.missing_rinex] == sorted(set(range(1, 5)) - set(days))
    if threshold:
        assert f'< {threshold:.0%}' in capsys.readouterr().out


@pytest.mark.parametrize('limit, expected', [(0.5, 'FILE_IGNORED_EXISTS_IN_DB'), (0.75, 'NEW_FILE')])
def test_download_decision(monkeypatch, limit, expected):
    from queue import Queue
    from types import SimpleNamespace
    from com import DownloadSources as sources

    archive = Mock()
    archive.get_rinex_record.return_value = [{'Completion': 0.5}]
    monkeypatch.setattr(sources.pyArchiveStruct, 'RinexStruct', lambda cnn: archive)
    monkeypatch.setattr(sources, 'StationInfo', Mock())
    outbox = Queue()
    sites = {0: SimpleNamespace(NetworkCode='abc', StationCode='test')}
    sources.thread_queue_all_files(Mock(), [60000], sites, outbox, min_rinex_completion=limit)
    assert isinstance(outbox.get_nowait(), getattr(sources.Msg, expected))
