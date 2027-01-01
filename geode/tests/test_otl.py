"""The native ocean tide loading convolution, against loads whose response is known."""

import functools
import http.server
import importlib.util
import multiprocessing
import threading

import numpy as np
import pytest

from geode.elasticity.diskload import diskload_with_geoid
from geode.otl.greens import EARTH_MASS, EARTH_RADIUS, LoadGreens
from geode.otl.grids import CONSTITUENTS, OceanMask, TideModel
from geode.otl.install import (NOTICE, OTLInstallError, build_model, check_build, check_model, download_model,
                               install_model, package_model)
from geode.otl.love_numbers import load_love, load_table
from geode.tests.com_scripts import COM
from geode.otl.loading import E2, SEAWATER_DENSITY, OceanTideLoading, format_blq, parse_blq

MEAN_DENSITY = EARTH_MASS / (4 / 3 * np.pi * EARTH_RADIUS ** 3)


class AllOcean:
    @staticmethod
    def is_ocean(lat, lon):
        return np.ones(len(lat), bool)


class Analytic:
    """Tide model given by a function of the geocentric unit vector."""

    def __init__(self, function):
        self.function = function

    def sample(self, lat, lon):
        phi, lam = np.arctan((1 - E2) * np.tan(np.radians(lat))), np.radians(lon)
        return self.function(np.cos(phi) * np.cos(lam), np.cos(phi) * np.sin(lam), np.sin(phi))[None].astype(complex)


@pytest.fixture(scope='module')
def greens():
    return {frame: LoadGreens(frame=frame) for frame in ('CE', 'CM')}


@pytest.mark.parametrize('frame, h1, l1', [('CE', -0.2861, 0.1040), ('CM', -1.2861, -0.8960)])
def test_degree_one_load(greens, frame, h1, l1):
    """A load proportional to x displaces by 3 rho_w / (rho_e (2n + 1)) times h'_1 x up and l'_1 grad x sideways."""
    lat, lon = 40.0, 25.0
    otl = OceanTideLoading(Analytic(lambda x, y, z: x), AllOcean, greens[frame])
    up, east, north = otl.displacement(lat, lon)[0].real
    phi, lam = np.arctan((1 - E2) * np.tan(np.radians(lat))), np.radians(lon)
    scale = SEAWATER_DENSITY / MEAN_DENSITY
    assert up == pytest.approx(scale * h1 * np.cos(phi) * np.cos(lam), rel=3e-3)
    assert east == pytest.approx(scale * l1 * -np.sin(lam), rel=3e-3)
    assert north == pytest.approx(scale * l1 * -np.sin(phi) * np.cos(lam), rel=3e-3)


def test_degree_two_load(greens):
    h, l, _ = load_table()
    otl = OceanTideLoading(Analytic(lambda x, y, z: 1.5 * z ** 2 - 0.5), AllOcean, greens['CE'])
    up, east, north = otl.displacement(-35.0, 290.0)[0].real
    phi = np.arctan((1 - E2) * np.tan(np.radians(-35.0)))
    scale = 3 * SEAWATER_DENSITY / MEAN_DENSITY / 5
    assert up == pytest.approx(scale * h[2] * (1.5 * np.sin(phi) ** 2 - 0.5), rel=1e-2)
    assert north == pytest.approx(scale * l[2] * 3 * np.sin(phi) * np.cos(phi), rel=1e-2)
    assert abs(east) < 1e-9


@pytest.mark.parametrize('distance', [0.0, 5.0, 30.0])
def test_disk_load(greens, distance):
    """A 10 km disk of water beside the station: the near field, against the disk load code of geode.elasticity."""
    h, l, k = load_table()
    u, v, _ = (np.ravel(x) for x in diskload_with_geoid(
        np.degrees(10 / 6371), 0, np.degrees(np.array([distance, 40.0]) / 6371), SEAWATER_DENSITY / 1000, 0,
        40000, h, k, l))
    centre = np.radians(distance / 111.19492664)        # disk due north of a station on the equator
    radius = np.radians(10 / 111.19492664)

    def disk(x, y, z):
        return (np.cos(centre) * x + np.sin(centre) * z > np.cos(radius)).astype(float)

    up, east, north = OceanTideLoading(Analytic(disk), AllOcean, greens['CE']).displacement(0.0, 0.0)[0].real
    assert up * 1000 == pytest.approx(u[0], rel=2e-2)
    assert north * 1000 == pytest.approx(-v[0], rel=3e-2, abs=1e-3)
    assert abs(east) < 1e-9


@pytest.mark.parametrize('n, h, l, k', [(2, -0.990, 0.0239, -0.3025), (3, -1.050, 0.0698, -0.1941),
                                        (10, -1.422, 0.0281, -0.0686)])
def test_love_numbers(n, h, l, k):
    """PREM values distributed with gravity-toolkit, to 2 per cent."""
    assert load_love(n) == pytest.approx((h, l, k), rel=2e-2)


def test_love_number_limit():
    """At high degree the response is that of a half space of upper crust (Farrell 1972, eq. 32)."""
    g, big_g = 9.8259, 6.6743e-11
    mu = 2600 * 3200.0 ** 2
    lam = 2600 * 5800.0 ** 2 - 2 * mu
    h, l, _ = load_love(30000)
    scale = g ** 2 / (4 * np.pi * big_g)
    assert h == pytest.approx(-scale * (lam + 2 * mu) / (mu * (lam + mu)), rel=2e-3)
    assert 30000 * l == pytest.approx(scale / (lam + mu), rel=2e-3)


def test_fes_reader(tmp_path):
    h5py = pytest.importorskip('h5py')
    lat, lon = np.linspace(-90, 90, 19), np.arange(0, 360, 10.0)
    amplitude, phase = np.full((19, 36), 50.0), np.full((19, 36), 30.0)
    amplitude[4, 5] = phase[4, 5] = 1.8446744e19
    with h5py.File(tmp_path / 'm2.nc', 'w') as f:
        for name, v in (('lat', lat), ('lon', lon), ('amplitude', amplitude), ('phase', phase)):
            f[name] = v
        f['amplitude'].attrs['units'] = np.array([b'cm'])       # as AVISO writes it
    z = TideModel.read_fes(tmp_path, 'm2')
    assert np.isnan(z[4, 5])
    assert z[0, 0] == pytest.approx(0.5 * np.exp(1j * np.pi / 6))


def test_tide_model_round_trip(tmp_path):
    lat, lon = np.meshgrid(np.linspace(-90, 90, 181), np.arange(360), indexing='ij')
    wet = (lon > 100) & (lon < 300)
    z = np.where(wet, np.cos(np.radians(lat)) * np.exp(1j * np.radians(lon)), np.nan)
    TideModel.build(tmp_path, 'test', {'m2': z})
    model = TideModel(tmp_path)
    area = np.cos(np.radians(lat)) * wet
    mean = (np.nan_to_num(z) * area).sum() / area.sum()
    got = model.sample(np.array([10.0, 10.0, 10.5, 10.0]), np.array([150.0, 100.6, 150.0, 100.4]))[0]
    assert got[0] == pytest.approx(z[100, 150] - mean, abs=1e-6)
    assert got[1] == pytest.approx(z[100, 101] - mean, abs=1e-6)       # the dry node 100 takes the tide of 101
    assert got[2] == pytest.approx((z[100, 150] + z[101, 150]) / 2 - mean, abs=1e-6)
    assert got[3] == 0                                                  # the nearest node is dry


def test_shipped_ocean_mask():
    """Open ocean, land, the Caspian Sea (a lake), an ice shelf cavity, and both sides of a narrow coast."""
    lat = np.array([0.0, -10.0, 42.0, -80.0, -34.80, -34.92, 48.25])
    lon = np.array([-30.0, -55.0, 50.5, -175.0, -57.80, -57.93, -123.5])
    assert OceanMask().is_ocean(lat, lon).tolist() == [True, False, False, True, True, False, True]


def test_mask_in_forked_processes():
    """Processes that inherit an open mask must not disturb each other's reads."""
    lat, lon = np.meshgrid(np.arange(-60, 70, 9.7), np.arange(0, 360, 9.7))
    expected, mask = OceanMask().is_ocean(lat.ravel(), lon.ravel()), OceanMask()
    with multiprocessing.get_context('fork').Pool(4) as pool:
        for got in pool.starmap(mask.is_ocean, [(lat.ravel(), lon.ravel())] * 4, chunksize=1):
            assert (got == expected).all()


def test_missing_files_are_named(tmp_path):
    for c in CONSTITUENTS[1:]:
        (tmp_path / (c + '.nc')).touch()
    with pytest.raises(OTLInstallError, match=r'lacks the tide files: m2\.nc \(steps 1 to 3\)'):
        check_build(tmp_path)
    with pytest.raises(OTLInstallError, match='tides.npy, tides.npz'):
        check_model(tmp_path)


def test_install_model(tmp_path):
    source, target = tmp_path / 'built', tmp_path / 'geode' / 'tides'
    for value in (1.0, 2.0):            # the second one replaces the first
        TideModel.build(source, 'v%d' % value, {'m2': np.array([[value, -value]] * 3, complex)})
        install_model(source, target)
        assert TideModel(target).name == 'v%d' % value
    assert sorted(f.name for f in target.iterdir()) == ['tides.npy', 'tides.npz']
    with pytest.raises(OTLInstallError, match='already the installed model'):
        install_model(target, target)
    (source / 'tides.npz').unlink()
    with pytest.raises(OTLInstallError, match='lacks: tides.npz'):
        install_model(source, target)
    assert TideModel(target).name == 'v2'       # untouched by the failure


@pytest.fixture
def web(tmp_path):
    """A web server of the folder it returns, and its address."""
    folder = tmp_path / 'web'
    folder.mkdir()
    handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(folder))
    with http.server.ThreadingHTTPServer(('127.0.0.1', 0), handler) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        yield folder, 'http://127.0.0.1:%d/' % server.server_port
        server.shutdown()


def test_package_and_download(tmp_path, web, monkeypatch):
    folder, address = web
    built, target = tmp_path / 'built', tmp_path / 'tides'
    TideModel.build(built, 'FES2014b', {'m2': np.ones((3, 2), complex) * [1, -1]})
    with pytest.raises(OTLInstallError, match='has no NOTICE.txt'):
        package_model(built, folder / 'model.zip')
    (built / NOTICE).write_text('credit')
    checksum = package_model(built, folder / 'model.zip')

    with monkeypatch.context() as m:
        m.setattr('geode.otl.install.DOWNLOAD_URL', None)
        with pytest.raises(OTLInstallError, match='no published tide model'):
            download_model(target)
    with pytest.raises(OTLInstallError, match='checksum differs'):
        download_model(target, address + 'model.zip', '0' * 64)
    with pytest.raises(OTLInstallError, match='download failed'):
        download_model(target, address + 'missing.zip', checksum)
    assert not list(target.iterdir())           # nothing left behind by the failures

    download_model(target, address + 'model.zip', checksum)
    assert TideModel(target).name == 'FES2014b'
    assert sorted(f.name for f in target.iterdir()) == ['NOTICE.txt', 'tides.npy', 'tides.npz']


class Flaky(http.server.BaseHTTPRequestHandler):
    """Serves `content`, with ranges, but drops the connection after 1000 bytes of each answer."""
    content = b''
    asked = []

    def do_GET(self):
        header = self.headers.get('Range')
        self.asked.append(header)
        start = int(header[6:-1]) if header else 0
        if start >= len(self.content):
            self.send_error(416)
            return
        self.send_response(206 if header else 200)
        if header:          # like Zenodo, without Content-Length
            self.send_header('Content-Range', 'bytes %d-%d/%d' % (start, len(self.content) - 1, len(self.content)))
        else:
            self.send_header('Content-Length', str(len(self.content)))
        self.end_headers()
        self.wfile.write(self.content[start:start + 1000])

    def log_message(self, *args):
        pass


def test_download_continues(tmp_path, monkeypatch):
    monkeypatch.setattr('geode.otl.install.time.sleep', lambda seconds: None)
    built, target = tmp_path / 'built', tmp_path / 'tides'
    TideModel.build(built, 'FES2014b', {'m2': np.random.default_rng(1).random((21, 40)) + 0j})
    (built / NOTICE).write_text('credit')
    checksum = package_model(built, tmp_path / 'model.zip')
    Flaky.content, Flaky.asked = (tmp_path / 'model.zip').read_bytes(), []
    assert len(Flaky.content) > 3000
    target.mkdir()
    (target / (checksum[:12] + '.part')).write_bytes(Flaky.content[:700])        # left by an earlier run
    with http.server.ThreadingHTTPServer(('127.0.0.1', 0), Flaky) as server:
        threading.Thread(target=server.serve_forever, daemon=True).start()
        download_model(target, 'http://127.0.0.1:%d/model.zip' % server.server_port, checksum, lambda message: None)
        server.shutdown()
    assert Flaky.asked[:3] == ['bytes=700-', 'bytes=1700-', 'bytes=2700-']
    assert sorted(f.name for f in target.iterdir()) == ['NOTICE.txt', 'tides.npy', 'tides.npz']


def test_build_writes_the_credit(tmp_path):
    h5py = pytest.importorskip('h5py')
    for c in CONSTITUENTS:
        with h5py.File(tmp_path / (c + '.nc'), 'w') as f:
            f['lat'], f['lon'] = np.linspace(-90, 90, 19), np.arange(0, 360, 10.0)
            f['amplitude'], f['phase'] = np.ones((19, 36)), np.ones((19, 36))
            f['amplitude'].attrs['units'] = 'cm'
    build_model(tmp_path, tmp_path / 'model', 'FES2014b', lambda message: None)
    notice = (tmp_path / 'model' / NOTICE).read_text()
    assert 'produced by Noveltis, Legos and CLS' in notice and 'License_Aviso.pdf' in notice


def test_blq_round_trip():
    rng = np.random.default_rng(1)
    d = (rng.normal(size=(11, 3)) + 1j * rng.normal(size=(11, 3))) * 0.01
    text = format_blq('igm1', -34.57, -58.44, 50.7, d, CONSTITUENTS, 'FES2014b')
    assert np.abs(parse_blq(text) - d).max() < 1e-4
    # the fixed columns GPSPACE reads: 1X,11F7.5 and 1X,11F7.1
    rows = text.split('\n')[-7:-1]
    assert all(len(row) == 78 for row in rows)


class FakeCnn:
    """The stations table: igs.algo exists, nothing else does."""

    def __init__(self):
        self.updates = []

    def query(self, sql):
        self.found = [{'StationCode': 'algo'}] if "'algo'" in sql else []
        return self

    def dictresult(self):
        return self.found

    def update(self, table, values, **key):
        self.updates.append((table, key, values['Harpos_coeff_otl']))


@pytest.fixture
def ocean_loading():
    spec = importlib.util.spec_from_file_location('OceanLoading', COM / 'OceanLoading.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def oso_reply(cmc, d):
    record = format_blq('igs_algo', 45.96, -78.07, 200.0, d, CONSTITUENTS, 'FES2014b')
    at = record.index('  igs_algo')
    header, body = record[:at].replace('CMC:  NO', 'CMC:  ' + cmc), record[at:]
    return header + body + '\n' + body.replace('igs_algo', 'igs_none') + ' END TABLE\n'


def test_import_reply(tmp_path, ocean_loading, capsys):
    d = np.full((11, 3), 0.01 + 0.002j)
    (tmp_path / 'reply.blq').write_text(oso_reply('NO', d))
    cnn = FakeCnn()
    ocean_loading.import_reply(cnn, str(tmp_path / 'reply.blq'))
    (table, key, stored), = cnn.updates
    assert (table, key) == ('stations', {'NetworkCode': 'igs', 'StationCode': 'algo'})
    assert np.abs(parse_blq(stored) - d).max() < 1e-4
    assert 'igs.none is not in the database' in capsys.readouterr().out


def test_import_refuses_centre_of_mass_correction(tmp_path, ocean_loading):
    (tmp_path / 'reply.blq').write_text(oso_reply('YES', np.full((11, 3), 0.01 + 0j)))
    cnn = FakeCnn()
    with pytest.raises(SystemExit, match='CMC: YES'):
        ocean_loading.import_reply(cnn, str(tmp_path / 'reply.blq'))
    assert not cnn.updates
