"""Exercise PlotETM exports without a database."""
from types import SimpleNamespace

import numpy as np
import pytest

from geode.etm.core.data_classes import (
    AdjustmentResults, ModelingParameters, SolutionOptions, StationMetadata,
)
from geode.etm.core.etm_engine import EtmEngine
from geode.etm.least_squares.least_squares import AdjustmentStrategy


@pytest.fixture
def engine():
    etm = EtmEngine.__new__(EtmEngine)
    modeling = ModelingParameters()
    modeling.data_model_window = [(0, 120)]
    etm.config = SimpleNamespace(network_code='abc', station_code='test',
                                 metadata=StationMetadata(), solution=SolutionOptions(),
                                 modeling=modeling)
    etm.design_matrix = SimpleNamespace(functions=[])
    t = np.arange(121)
    etm.solution_data = SimpleNamespace(time_vector=t, time_vector_mjd=60000 + t, frames=[])
    results = []
    for period in (10, 15, 20):
        y = np.sin(2*np.pi*t[1:-1]/period)
        y[2] = 500
        results.append(AdjustmentResults(residuals=y, outlier_flags=y < 2,
                                         spectral_index_random_noise=-1.25))
    etm.fit = SimpleNamespace(results=results, covar=np.eye(3), cross_covariance={})
    return etm


def test_lsp_only(engine):
    data = engine.save_etm(dump_periodogram=True)
    assert data['raw_results'] is None
    for spec, period in zip(data['periodogram'], (10, 15, 20), strict=True):
        frequency = spec['periodogram_frequencies']
        power = spec['periodogram_power']
        assert len(frequency) == len(power) > 0
        assert frequency[np.argmax(power)] == pytest.approx(1/period, abs=0.001)


def test_raw_without_lsp(engine, monkeypatch):
    def unexpected(*args):
        pytest.fail('raw export should not compute a periodogram')

    monkeypatch.setattr(AdjustmentStrategy, 'compute_plomb', unexpected)
    data = engine.save_etm(dump_raw_results=True, dump_periodogram=False)
    assert 'periodogram' not in data
    for raw in data['raw_results']:
        assert 'periodogram_frequencies' not in raw
        assert 'periodogram_power' not in raw
        assert raw['spectral_index_random_noise'] == -1.25
        assert 'spectral_index_stochastic_noise' in raw


def test_combined_and_legacy_export(engine):
    for result in engine.fit.results:
        result.periodogram_frequencies = np.array([0.0123456789])
        result.periodogram_power = np.array([1.e-10])
    data = engine.save_etm(dump_raw_results=True, dump_periodogram=True)
    legacy = engine.save_etm(dump_raw_results=True)
    for raw, spec, old in zip(data['raw_results'], data['periodogram'], legacy['raw_results'], strict=True):
        assert 'periodogram_power' not in raw
        assert spec['periodogram_power'] == old['periodogram_power'] == [1.e-10]
        assert spec['periodogram_frequencies'] == old['periodogram_frequencies'] == [0.0123456789]


def test_missing_residuals(engine):
    engine.fit.results = [AdjustmentResults() for _ in range(3)]
    data = engine.save_etm(dump_periodogram=True)
    assert data['periodogram'] == [{'periodogram_frequencies': [], 'periodogram_power': []}] * 3
    assert not engine.load_from_json(data)


def test_cli_help():
    from geode.tests.com_scripts import run_com_script

    result = run_com_script('PlotETM.py', '-h')
    assert result.returncode == 0, result.stderr
    assert 'lsp' in result.stdout
