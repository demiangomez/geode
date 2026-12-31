#!/usr/bin/env python

"""
Project: GeoDE
Date: 10/10/17 9:10 AM
Author: Demian D. Gomez

User interface to plot and save JSON files of ETM objects.
Type python PlotETM.py -h for usage help
"""
import os, sys

# limit BLAS/OpenMP threading to 1 so this script can be run in parallel
# (multiple processes) without each process spawning its own thread pool
# and oversubscribing the CPU. Must be set before numpy/scipy are imported.
os.environ['OMP_NUM_THREADS'] = '1'           # OpenMP (general)
os.environ['MKL_NUM_THREADS'] = '1'           # Intel MKL
os.environ['OPENBLAS_NUM_THREADS'] = '1'      # OpenBLAS
os.environ['NUMEXPR_NUM_THREADS'] = '1'       # NumExpr
os.environ['VECLIB_MAXIMUM_THREADS'] = '1'    # macOS Accelerate framework

import argparse
import logging
from dataclasses import asdict
from datetime import datetime

# deps
import numpy as np
import xml.etree.ElementTree as ET
import zipfile
from io import BytesIO
import matplotlib
from tqdm import tqdm

# app
from geode import dbConnection
from geode.pyDate import Date
from geode.metadata.station_info import StationInfo
from geode.etm.core.logging_config import setup_etm_logging
from geode.etm.core.etm_engine import EtmEngine, EtmSolutionType
from geode.etm.core.etm_config import EtmConfig
from geode.etm.core.s_score import ScoreTable
from geode.etm.core.type_declarations import JumpType
from geode.etm.data.solution_data import SolutionDataException
from geode.etm.core.data_classes import (AdjustmentModels, SolutionType, CovarianceFunction,
                                          ModelingParameters, SolutionOptions, StationMetadata,
                                         JumpParameters, ValidationRules)
from geode.etm.etm_functions.polynomial import PolynomialFunction
from geode.etm.etm_functions.periodic import PeriodicFunction
from geode.etm.etm_functions.jumps import JumpFunction
from geode.Utils import (process_date,
                          process_stnlist,
                          station_list_help,
                          SmartHelpFormatter,
                          stationID,
                          print_columns,
                          add_version_argument,
                          lla2ecef, get_country_code,
                          file_write,
                          load_json,
                          process_date_str)


# Map verbosity to logging levels
VERBOSITY_MAP = {
    'quiet': logging.CRITICAL,  # or logging.NOTSET to disable all
    'info': logging.INFO,
    'debug': logging.DEBUG
}

class TqdmLoggingHandler(logging.Handler):
    """Routes log records through tqdm.write so the progress bar isn't overwritten."""
    def emit(self, record):
        try:
            tqdm.write(self.format(record))
            self.flush()
        except Exception:
            self.handleError(record)


# Collects query-mode output from parallel workers, printed after wait()
etm_query_results = []


def callback_etm_plot(job):
    global etm_query_results
    if job.result is not None:
        error_msg, query_output, station_id = job.result
        if error_msg:
            tqdm.write(' -- Error processing %s:\n%s' % (station_id, error_msg))
        else:
            tqdm.write(' >> Successfully plotted %s' % station_id)
        if query_output:
            etm_query_results.append(query_output)
    elif job.exception:
        tqdm.write(' -- Unhandled job exception:\n%s' % str(job.exception))


def process_etm_station(stn, args_dict, from_kmz):
    """
    Dispy worker: fully self-contained per-station ETM processing.
    args_dict is vars(args) plus two precomputed keys:
      _plot_dates  -> result of process_plot_dates(args)
      _fit_dates   -> result of process_fit_dates(args)
    Returns (error_msg, query_output, station_id).
    """
    import sys, os, traceback, io, logging
    import numpy as np
    import matplotlib
    if not args_dict.get('interactive'):
        matplotlib.use('Agg')

    from geode import dbConnection
    from geode.pyDate import Date
    from geode.etm.core.logging_config import setup_etm_logging
    from geode.etm.core.etm_engine import EtmEngine, EtmSolutionType
    from geode.etm.core.etm_config import EtmConfig
    from geode.etm.core.type_declarations import JumpType
    from geode.etm.data.solution_data import SolutionDataException
    from geode.etm.core.data_classes import (AdjustmentModels, SolutionType, CovarianceFunction,
                                              ModelingParameters, SolutionOptions,
                                              JumpParameters, ValidationRules)
    from geode.etm.etm_functions.polynomial import PolynomialFunction
    from geode.etm.etm_functions.periodic import PeriodicFunction
    from geode.etm.etm_functions.jumps import JumpFunction
    from geode.Utils import process_date_str, load_json, lg2ct

    ADJUSTMENT_MODEL_MAP = {
        'rls': AdjustmentModels.ROBUST_LEAST_SQUARES,
        'lsc': AdjustmentModels.LSQ_COLLOCATION,
        'gls': AdjustmentModels.NOISE_COVARIANCE_GLS,
    }
    COVARIANCE_MAP = {
        'arma': CovarianceFunction.ARMA,
        'gaussian': CovarianceFunction.GAUSSIAN,
    }
    VERBOSITY_MAP = {
        'quiet': logging.CRITICAL,
        'info':  logging.INFO,
        'debug': logging.DEBUG,
    }

    setup_etm_logging(level=VERBOSITY_MAP[args_dict['verbosity']])

    net  = stn['network_code'] if from_kmz else stn['NetworkCode']
    stnm = stn['station_code'] if from_kmz else stn['StationCode']
    station_id = '%s.%s' % (net, stnm)

    try:
        cnn = dbConnection.Cnn('gnss_data.cfg')

        solution_options = SolutionOptions()
        no_save_db = args_dict['no_save_database']

        if not args_dict['filename']:
            solution_options.solution_type = SolutionType.from_code(args_dict['solution'])
            solution_options.stack_name    = args_dict['solution']
        else:
            fname = args_dict['filename'].replace('{net}', net).replace('{stn}', stnm)
            solution_options.solution_type = SolutionType.NGL
            solution_options.stack_name    = 'external file'
            solution_options.format        = args_dict['format']
            solution_options.filename      = fname
            no_save_db = True

        # not given: keep the ModelingParameters default (the same for every caller)
        psb = args_dict['post_seismic_back']
        if psb is None:
            time_back = None
        elif any(c in psb for c in ('_', '.', '/')):
            time_back = process_date_str(psb)
        else:
            time_back = int(psb) * 365

        if from_kmz:
            config = EtmConfig(net, stnm, json_file=stn,
                               solution_options=solution_options,
                               post_seismic_back_lim=time_back,
                               earthquake_magnitude_limit=args_dict['s_score_mag_limit'],
                               earthquakes_cherry_picked=args_dict['force_earthquakes'])
        else:
            config = EtmConfig(net, stnm, cnn=cnn,
                               solution_options=solution_options,
                               post_seismic_back_lim=time_back,
                               earthquake_magnitude_limit=args_dict['s_score_mag_limit'],
                               earthquakes_cherry_picked=args_dict['force_earthquakes'])

        config.language = args_dict['language'].lower()
        config.plotting_config.plot_time_window = args_dict['_plot_dates']

        remove = args_dict['remove']
        if remove is not None:
            if not len(remove):
                remove = ['poly', 'per', 'jumps', 'stoch']
            config.plotting_config.plot_remove_polynomial  = 'poly'  in remove
            config.plotting_config.plot_remove_jumps       = 'jumps' in remove
            config.plotting_config.plot_remove_periodic    = 'per'   in remove
            # stoch = both the signal and the noise; stoch_s/stoch_n remove each independently
            config.plotting_config.plot_remove_stochastic_signal = 'stoch' in remove or 'stoch_s' in remove
            config.plotting_config.plot_remove_stochastic_noise  = 'stoch' in remove or 'stoch_n' in remove

        if args_dict.get('interactive'):
            config.plotting_config.interactive = True
        else:
            config.plotting_config.filename = args_dict['directory']
        config.plotting_config.plot_show_outliers    = 'out'       in args_dict['plot_options']
        config.plotting_config.plot_residuals_mode   = 'residuals' in args_dict['plot_options']
        config.plotting_config.plot_missing_solutions= 'missing'   in args_dict['plot_options']
        config.plotting_config.plot_no_model         = 'no-model'  in args_dict['plot_options']

        config.modeling.postseismic_min_separability = args_dict['postseismic_min_separability']
        config.modeling.relaxation          = np.array(args_dict['default_relax'])
        config.modeling.data_model_window   = args_dict['_fit_dates']

        # --- prefit models (inlined from get_prefit_models) ---
        user_prefit_models = []
        prefit_args = args_dict['prefit_model']
        if prefit_args:
            fmap_str = {'poly': 'polynomial', 'per': 'periodic', 'jump': 'jump'}
            fmap     = {'poly': PolynomialFunction, 'per': PeriodicFunction, 'jump': JumpFunction}
            funcs    = load_json(prefit_args[0])['functions']
            cur      = prefit_args[1]
            i = 2
            while i < len(prefit_args):
                if cur == 'jump':
                    mjd = process_date_str(prefit_args[i]).mjd
                    jf  = [f for f in funcs if f['object'] == fmap_str[cur]
                           and f['jump_date']['mjd'] == mjd]
                    fn  = fmap[cur](config, time_vector=np.array([0]),
                                   date=Date(**jf[0]['jump_date']),
                                   jump_type=JumpType.UNDETERMINED, fit=True)
                    i += 1
                else:
                    jf = [f for f in funcs if f['object'] == fmap_str[cur]]
                    fn = fmap[cur](config)
                fn.load_from_json(jf[0])
                user_prefit_models.append(fn)
                i += 1
        config.modeling.prefit_models = user_prefit_models

        config.modeling.check_jump_collisions = not args_dict['no_jump_check']
        config.modeling.least_squares_strategy.adjustment_model = \
            ADJUSTMENT_MODEL_MAP[args_dict['least_squares_strategy']]
        config.modeling.fit_auto_detected_jumps        = args_dict['fit_auto_jumps'][0] is not None
        config.modeling.fit_auto_detected_jumps_method = args_dict['fit_auto_jumps'][0]
        config.modeling.least_squares_strategy.iterations          = args_dict['max_iterations']
        config.modeling.least_squares_strategy.noise_variance_factors = args_dict['variance_factors']
        config.modeling.least_squares_strategy.noise_cross_covariance = args_dict['cross_covariance']
        config.modeling.least_squares_strategy.noise_detection        = args_dict['periodic_detection']
        config.modeling.least_squares_strategy.noise_snr_min          = args_dict['snr_min']
        config.modeling.least_squares_strategy.noise_taper_alpha      = args_dict['taper_alpha']
        config.modeling.least_squares_strategy.noise_p_min_days       = args_dict['p_min_days']
        config.modeling.least_squares_strategy.noise_signal_alpha_min = args_dict['signal_alpha_min']
        config.modeling.least_squares_strategy.sigma_filter_limit  = args_dict['sigma_limit']
        config.modeling.least_squares_strategy.covariance_function = \
            COVARIANCE_MAP[args_dict['covariance'][0]]

        # --- constraints (inlined from get_constraints) ---
        user_constraints = []
        const_args = args_dict['constraints']
        if const_args:
            fmap_str = {'poly': 'polynomial', 'per': 'periodic', 'jump': 'jump'}
            fmap     = {'poly': PolynomialFunction, 'per': PeriodicFunction, 'jump': JumpFunction}
            funcs    = load_json(const_args[0])['functions']
            cur      = const_args[1]
            arg_count = 0
            i = 2
            while i < len(const_args):
                if arg_count == 0:
                    if cur == 'jump':
                        mjd = process_date_str(const_args[i]).mjd
                        jf  = [f for f in funcs if f['object'] == fmap_str[cur]
                               and f['jump_date']['mjd'] == mjd]
                        fn  = fmap[cur](config, time_vector=np.array([0]),
                                       date=Date(**jf[0]['jump_date']),
                                       jump_type=JumpType.UNDETERMINED, fit=False)
                        i += 1
                    else:
                        jf = [f for f in funcs if f['object'] == fmap_str[cur]]
                        fn = fmap[cur](config)
                    fn.load_from_json(jf[0])
                    params = np.zeros_like(fn.p.params[0], dtype=bool)
                    user_constraints.append(fn)
                    arg_count += 1
                else:
                    if const_args[i] in fmap_str:
                        for j in range(3):
                            user_constraints[-1].p.params[j][~params] = np.nan
                            user_constraints[-1].p.sigmas[j][~params] = np.nan
                        arg_count = 0
                        cur = const_args[i]
                    else:
                        params[int(const_args[i][1])] = True
                        arg_count += 1
                    i += 1
            for j in range(3):
                user_constraints[-1].p.params[j][~params] = np.nan
                user_constraints[-1].p.sigmas[j][~params] = np.nan
        config.modeling.least_squares_strategy.constraints = user_constraints

        cov = args_dict['covariance']
        if cov[0] == 'arma' and len(cov) > 1:
            config.modeling.least_squares_strategy.arma_roots  = cov[1]
        if cov[0] == 'arma' and len(cov) > 2:
            config.modeling.least_squares_strategy.arma_points = cov[2]

        os.makedirs(args_dict['directory'], exist_ok=True)

        config.validation.max_condition_number = args_dict['max_condition_number']

        # --- custom relaxations (inlined from process_custom_relaxations) ---
        events, cur_event, cur_relax = [], None, []
        for arg in args_dict['event_relax']:
            try:
                cur_relax.append(float(arg))
            except ValueError:
                if cur_event is not None:
                    events.append((cur_event, cur_relax))
                cur_event, cur_relax = arg, []
        if cur_event is not None:
            events.append((cur_event, cur_relax))
        for event, relax in events:
            rs   = cnn.query_float("SELECT * FROM earthquakes WHERE id = '%s'" % event,
                                   as_dict=True)[0]
            date = Date(datetime=rs['date'])
            config.modeling.user_jumps.append(
                JumpParameters(jump_type=JumpType.COSEISMIC_JUMP_DECAY,
                               relaxation=relax, date=date, action='+'))

        etm = EtmEngine(config, cnn=cnn)
        # the noise model and cross-covariance diagnostics are not stored in the database: recompute the
        # fit to plot them. 'ellipses' needs this regardless of adjustment_model (the borrowed-residual-
        # correlation ellipse is always computed once NOISE_COVARIANCE_GLS fit, see
        # EtmFit.process_cross_covariance, but a DB-cached fit never repopulates it either way)
        plot_opts = args_dict['plot_options']
        force_recompute = ('no-plots' not in plot_opts and
                           (('covariance' in plot_opts and config.modeling.least_squares_strategy.adjustment_model ==
                             AdjustmentModels.NOISE_COVARIANCE_GLS) or
                            'ellipses' in plot_opts))
        etm.run_adjustment(cnn=cnn,
                           try_save_to_db=not no_save_db,
                           try_loading_db=not no_save_db,
                           force_computation=force_recompute)

        json_opts = args_dict['json']
        if json_opts is not None:
            etm.save_etm(filename=args_dict['directory'],
                         dump_observations  ='obs' in json_opts,
                         dump_design_matrix ='dmx' in json_opts,
                         dump_raw_results   ='raw' in json_opts,
                         dump_model         ='mod' in json_opts)

        if 'no-plots' not in args_dict['plot_options']:
            etm.plot()
            if 'hist' in args_dict['plot_options']:
                etm.plot_hist()
            if 'covariance' in args_dict['plot_options']:
                etm.plot_noise()
                etm.plot_noise_cross()
            if 'ellipses' in args_dict['plot_options']:
                etm.plot_ellipses()

        # --- query output (inlined from print_query, captured to string) ---
        query_output = None
        if args_dict['query']:
            buf        = io.StringIO()
            mode_obs   = (EtmSolutionType.MODEL
                          if args_dict['query'][0] == 'model'
                          else EtmSolutionType.OBSERVATION)
            date_index = 1
            strp       = ''
            extrapolate = False

            if etm.config.modeling.status == etm.config.modeling.status.POSTFIT:
                if 'vel' in args_dict['query']:
                    date_index += 1
                    vxyz = []
                    for x in etm.design_matrix.functions:
                        if x.p.object == 'polynomial':
                            vxyz += [p[1] for p in x.p.params]
                    if vxyz:
                        vxyz = lg2ct(vxyz[0], vxyz[1], vxyz[2],
                                     etm.config.metadata.lat[0],
                                     etm.config.metadata.lon[0])
                        strp = '%8.5f %8.5f %8.5f ' % (vxyz[0].item(),
                                                         vxyz[1].item(),
                                                         vxyz[2].item())
                if 'per' in args_dict['query']:
                    date_index += 1
                    pxyz = []
                    for x in etm.design_matrix.functions:
                        if x.p.object == 'periodic':
                            for k in range(3):
                                pxyz += ['%8.5f' % (p * 1000)
                                         for p in x.p.params[k].tolist()]
                    strp += ' '.join(pxyz)
                if 'extrapolate' in args_dict['query']:
                    date_index += 1
                    extrapolate = True

            q_date   = [process_date_str(d) for d in args_dict['query'][date_index:]]
            solution = etm.get_position(q_date, mode_obs)

            for i, d in enumerate(q_date):
                sid = etm.config.get_station_id()
                if extrapolate or (etm.config.metadata.first_obs < d
                                   < etm.config.metadata.last_obs):
                    buf.write(' %s %14.5f %14.5f %14.5f %8.3f %s -> %s\n'
                              % (sid,
                                 solution['position'][0][i],
                                 solution['position'][1][i],
                                 solution['position'][2][i],
                                 d.fyear, strp, solution['source']))
                else:
                    buf.write(' %s %14s %14s %14s %8.3f %s -> %s\n'
                              % (sid, 'NaN', 'NaN', 'NaN',
                                 d.fyear, strp, solution['source']))
            query_output = buf.getvalue()

        return None, query_output, station_id

    except SolutionDataException as e:
        return str(e), None, station_id
    except Exception:
        return traceback.format_exc(), None, station_id

ADJUSTMENT_MODEL_MAP = {
    'rls': AdjustmentModels.ROBUST_LEAST_SQUARES,
    'lsc': AdjustmentModels.LSQ_COLLOCATION,
    'gls': AdjustmentModels.NOISE_COVARIANCE_GLS
}

COVARIANCE_MAP = {
    'arma': CovarianceFunction.ARMA,
    'gaussian': CovarianceFunction.GAUSSIAN
}

def read_kml_or_kmz(cnn: dbConnection.Cnn, file_path: str,
                    metadata: str, s_score_mag_limit: float,
                    filenames: str, str_format: str):
    # Check if the file is a KMZ (by its extension)
    if file_path.endswith('.kmz'):
        # Open the KMZ file and read it in memory
        with zipfile.ZipFile(file_path, 'r') as kmz:
            # List all files in the KMZ archive
            kml_file = None
            for file_name in kmz.namelist():
                if file_name.endswith(".kml"):
                    kml_file = file_name
                    break

            if not kml_file:
                raise Exception("No KML file found in the KMZ archive")

            # Extract the KML file into memory (as a BytesIO object)
            kml_content = kmz.read(kml_file)
            kml_file = BytesIO(kml_content)

    else:
        # If the file is a regular KML, process it directly
        kml_file = open(file_path, 'r')

    # Extract coordinates from the KML file
    placemarks = extract_placemarks(kml_file)

    # Close the file if it was opened from the filesystem
    if not isinstance(kml_file, BytesIO):
        kml_file.close()

    stnlist = []

    for stnm, coord in placemarks:
        network_code, station_code = stnm.split('.')

        ecef = lla2ecef(np.array([coord[0][0], coord[1][0], coord[2][0]]))

        # if a connection to the database is available, get s-scores
        if cnn:
            # to accelerate the process of retrieving the s-score, we load the dates of the time series
            filename = filenames.replace('{net}', network_code).replace('{stn}', station_code)
            ts = np.genfromtxt(filename)

            dd = []
            for k in ts:
                d = {}
                for i, f in enumerate(str_format):
                    if f in ('gpsWeek', 'gpsWeekDay', 'year', 'doy', 'fyear', 'month', 'day', 'mjd'):
                        d[f] = k[i]
                dd.append(d)

            dd = [Date(**d) for d in dd]

            # now compute the s-score
            score = ScoreTable(cnn, network_code, station_code,
                               lat=coord[0][0], lon=coord[1][0],
                               sdate=min(dd),
                               edate=max(dd),
                               magnitude_limit=s_score_mag_limit)
            score_table = score.table
        else:
            score_table = []

        if metadata:
            stn = StationInfo(cnn=None, NetworkCode=network_code, StationCode=station_code)
            stninfo = [item.to_json() for item in stn.parse_station_info(metadata)
                       if item.StationCode == station_code]
        else:
            stninfo = []

        station_meta = StationMetadata(
            name='unknown',
            country_code=get_country_code(coord[0], coord[1]),
            lon=np.array(coord[1]),
            lat=np.array(coord[0]),
            height=np.array(coord[2]),
            auto_x=np.array(ecef[0]),
            auto_y=np.array(ecef[1]),
            auto_z=np.array(ecef[2]),
            max_dist=1000,  # increase the allowable distance to avoid problems with aprox coordinates
            )
        # put in a dict, not stationinfo objects
        station_meta.station_information = stninfo

        # create a station list with dictionaries for sites
        stnlist.append({
            'network_code': network_code,
            'NetworkCode': network_code,
            'station_code': station_code,
            'StationCode': station_code,
            'solution_options': asdict(SolutionOptions(SolutionType.NGL, 'file')),
            'modeling_params': asdict(ModelingParameters(
                earthquake_jumps=score_table
            )),
            'station_meta': asdict(station_meta)
        })
    # for debugging
    # file_write('test.json', json.dumps(stnlist, indent=4, sort_keys=False, cls=EtmEncoder))

    return stnlist


# Helper function to extract placemark and coordinates from a KML file
def extract_placemarks(kml_file):
    tree = ET.parse(kml_file)
    root = tree.getroot()

    # Define the KML namespace
    ns = {'kml': 'http://www.opengis.net/kml/2.2'}

    # Initialize list to store placemark names and coordinates
    placemarks = []

    # Loop through all placemarks
    for placemark in root.findall('.//kml:Placemark', ns):
        # Extract the placemark name (if available)
        name_element = placemark.find('kml:name', ns)
        name = name_element.text if name_element is not None else "Unnamed"

        # Extract the coordinates for the placemark
        coordinates_list = []
        for coord in placemark.findall('.//kml:coordinates', ns):
            coords = coord.text.strip().split()
            for coord_str in coords:
                lon, lat, height = coord_str.split(',')  # Ignore the altitude (third value)
                coordinates_list.append([np.array([float(lat)]), np.array([float(lon)]), np.array([float(height)])])

        # Store the placemark name and its coordinates
        for coord in coordinates_list:
            placemarks.append((name, coord))

    return placemarks


def process_plot_dates(args):
    dates = None
    if args.plot_window:
        if len(args.plot_window) == 1:
            try:
                dates = process_date(args.plot_window, missing_input=None, allow_days=False)
                dates = (dates[0].fyear, )
            except ValueError:
                # an integer value
                dates = float(args.plot_window[0])
        else:
            dates = process_date(args.plot_window)
            dates = (dates[0].fyear, dates[1].fyear)

    return dates


def process_fit_dates(args):
    dates = []
    if args.fit_window is not None:
        if np.mod(len(args.fit_window), 2):
            raise ValueError('Fit dates must be given in start/end pairs')

        for i in range(0, len(args.fit_window), 2):
            try:
                dates.append([d.fyear for d in process_date(args.fit_window[i:i+2])])
            except ValueError:
                raise ValueError('Invalid fit dates')

    return None if not dates else dates


def print_query(args, etm: EtmEngine):

    from geode.Utils import lg2ct

    mode_obs = EtmSolutionType.MODEL if args.query[0] == 'model' else EtmSolutionType.OBSERVATION
    date_index = 1

    strp = ''
    extrapolate = False
    # if user requests velocity too, output it
    if etm.config.modeling.status == etm.config.modeling.status.POSTFIT:
        if 'vel' in args.query:
            date_index += 1
            vxyz = []
            for x in etm.design_matrix.functions:
                if x.p.object == 'polynomial':
                    vxyz += [p[1] for p in x.p.params]
            if vxyz:
                # don't forget to transform to XYZ!
                # @todo: change this to a method within the ETM
                vxyz = lg2ct(vxyz[0], vxyz[1], vxyz[2], etm.config.metadata.lat[0], etm.config.metadata.lon[0])
                strp = '%8.5f %8.5f %8.5f ' % (vxyz[0].item(), vxyz[1].item(), vxyz[2].item())

        if 'per' in args.query:
            date_index += 1
            pxyz = []
            for x in etm.design_matrix.functions:
                if x.p.object == 'periodic':
                    for i in range(3):
                        pxyz += ['%8.5f' % (p * 1000) for p in x.p.params[i].tolist()]
                    # also output seasonal terms, if requested
                    strp += ' '.join(pxyz)

        if 'extrapolate' in args.query:
            date_index += 1
            extrapolate = True

    q_date = []
    for d in args.query[date_index:]:
        q_date.append(process_date_str(d))

    solution = etm.get_position(q_date, mode_obs)

    for i, d in enumerate(q_date):
        if extrapolate:
            print(' %s %14.5f %14.5f %14.5f %8.3f %s -> %s' \
                  % (etm.config.get_station_id(), solution['position'][0][i],
                     solution['position'][1][i], solution['position'][2][i], d.fyear, strp, solution['source']))
        else:
            if etm.config.metadata.first_obs < d < etm.config.metadata.last_obs:
                print(' %s %14.5f %14.5f %14.5f %8.3f %s -> %s' \
                      % (etm.config.get_station_id(), solution['position'][0][i],
                         solution['position'][1][i], solution['position'][2][i], d.fyear, strp, solution['source']))
            else:
                print(' %s %14s %14s %14s %8.3f %s -> %s' \
                      % (etm.config.get_station_id(),'NaN', 'NaN', 'NaN', d.fyear, strp, solution['source']))


def get_prefit_models(config, args):

    user_prefit_models = []

    if args:
        function_map_str = {'poly': 'polynomial', 'per': 'periodic', 'jump': 'jump'}
        function_map = {'poly': PolynomialFunction, 'per': PeriodicFunction, 'jump': JumpFunction}
        # begin by loading the json
        functions = load_json(args[0])['functions']
        # read current function
        current_funct = args[1]
        # set i at the correct location
        i = 2
        while i < len(args):
            # find the json info for this function
            print(' -- Adding ' + function_map_str[current_funct] + ' as prefit model')
            if current_funct == 'jump':
                # if it is a jump assimilate the date also
                mjd = process_date_str(args[i]).mjd
                # find the correct jump
                jf = [funct for funct in functions if funct['object'] == function_map_str[current_funct]
                      and funct['jump_date']['mjd'] == mjd]
                # create instance of function
                funct = function_map[current_funct](config,
                                                    time_vector=np.array([0]),
                                                    date=Date(**jf[0]['jump_date']),
                                                    jump_type=JumpType.UNDETERMINED,
                                                    fit=True)
                i += 1
            else:
                jf = [funct for funct in functions if funct['object'] == function_map_str[current_funct]]
                # create instance of function
                funct = function_map[current_funct](config)

            if not len(jf):
                raise ValueError('Constraint function ' + function_map_str[current_funct] +
                                 ' with matching arguments could not be found')

            funct.load_from_json(jf[0])
            # append to constraints
            user_prefit_models.append(funct)
            i += 1

        for funct in user_prefit_models:
            print(funct.p.params)

    return user_prefit_models


def get_constraints(config, args):

    user_constraints = []
    if args:
        function_map_str = {'poly': 'polynomial', 'per': 'periodic', 'jump': 'jump'}
        function_map = {'poly': PolynomialFunction, 'per': PeriodicFunction, 'jump': JumpFunction}
        # begin by loading the json
        functions = load_json(args[0])['functions']
        # read current function
        current_funct = args[1]
        arg_count = 0
        # set i at the correct location
        i = 2
        while i < len(args):
            # get first element in const, which should be a function keyword
            if arg_count == 0:
                # find the json info for this function
                print(' -- Adding ' + function_map_str[current_funct] + ' as constraint')
                if current_funct == 'jump':
                    # if it is a jump assimilate the date also
                    mjd = process_date_str(args[i]).mjd
                    # find the correct jump
                    jf = [funct for funct in functions if funct['object'] == function_map_str[current_funct]
                          and funct['jump_date']['mjd'] == mjd]
                    # create instance of function
                    funct = function_map[current_funct](config,
                                                        time_vector=np.array([0]),
                                                        date=Date(**jf[0]['jump_date']),
                                                        jump_type=JumpType.UNDETERMINED,
                                                        fit=False)
                    i += 1
                else:
                    jf = [funct for funct in functions if funct['object'] == function_map_str[current_funct]]
                    # create instance of function
                    funct = function_map[current_funct](config)

                if not len(jf):
                    raise ValueError('Constraint function ' + function_map_str[current_funct] +
                                     ' with matching arguments could not be found')

                funct.load_from_json(jf[0])
                # to flag which parameters to use as constraints
                params = np.zeros_like(funct.p.params[0], dtype=bool)

                # append to constraints
                user_constraints.append(funct)
                arg_count += 1
            else:
                # check if we are at a new function or we have a new parameter to process
                if args[i] in function_map_str.keys():
                    # apply constraints
                    for j in range(3):
                        user_constraints[-1].p.params[j][~params] = np.nan
                        user_constraints[-1].p.sigmas[j][~params] = np.nan
                    # reset arg_count
                    arg_count = 0
                    # set new current_funct
                    current_funct = args[i]
                    print(' -- Found new constraint ' + current_funct)
                else:
                    print(' -- Assigning parameter ' + args[i])
                    # read and activate parameter if selected
                    params[int(args[i][1])] = True
                    arg_count += 1

                i += 1
        # if we arrived to the end of the argument list, apply the constraints to the last element
        # apply constraints
        for i in range(3):
            user_constraints[-1].p.params[i][~params] = np.nan
            user_constraints[-1].p.sigmas[i][~params] = np.nan

        for funct in user_constraints:
            print(funct.p.params)

    return user_constraints


def process_custom_relaxations(cnn:dbConnection.Cnn, config: EtmConfig, custom_relax):
    events = []
    current_event = None
    current_relaxations = []

    for arg in custom_relax:
        try:
            # Try to convert to float - if successful, it's a relaxation value
            relaxation = float(arg)
            current_relaxations.append(relaxation)
        except ValueError:
            # If conversion fails, it's an event ID
            # Save the previous event if it exists
            if current_event is not None:
                events.append((current_event, current_relaxations))

            # Start a new event
            current_event = arg
            current_relaxations = []

    # Don't forget the last event
    if current_event is not None:
        events.append((current_event, current_relaxations))

    # now process the relaxations
    for event, relax in events:
        rs = cnn.query_float("SELECT * FROM earthquakes WHERE id = '%s'" % event, as_dict=True)[0]
        date = Date(datetime=rs['date'])
        jump_params = JumpParameters(
            jump_type=JumpType.COSEISMIC_JUMP_DECAY,
            relaxation=relax,
            date=date,
            action='+')

        config.modeling.user_jumps.append(jump_params)


def main():
    # open (and immediately discard) a database connection before anything else.
    # Cnn.__init__ runs any pending schema migrations synchronously (see
    # dbConnection.run_db_migrations), so doing this first forces them to
    # complete here, in the main process, before --parallel forks off worker
    # processes below. Each worker opens its own Cnn() to talk to the database,
    # which re-triggers a migrations check every time it does; some of those
    # migration statements (CREATE OR REPLACE FUNCTION, COMMENT ON, ...) run
    # unconditionally on every connection rather than being gated behind an
    # existence check, so without this warm-up call, many workers starting
    # near-simultaneously could still race each other running them (see
    # MIGRATIONS_LOCK_ID in dbConnection.py, which serializes but does not
    # prevent that redundant work).
    dbConnection.Cnn('gnss_data.cfg', write_cfg_file=True)

    parser = argparse.ArgumentParser(description='Plot extended trajectory models (ETMs) '
                                                 'for station data stored in the database, json files, or text files',
                                     formatter_class=SmartHelpFormatter)

    parser.add_argument('stnlist', type=str, nargs='+',
                        help=SmartHelpFormatter.RAW_MARKER + station_list_help() +
                             '\n\nAlternatively, read station list from '
                             'kmz/kml file to obtain network codes and stations names')

    parser.add_argument('-sol', '--solution', type=str, metavar='{stack|ppp}', default='ppp',
                        help="Required: specify the GAMIT stack name or ppp to use GPSPACE solutions.")

    parser.add_argument('-lsq', '--least_squares_strategy',
                        choices=['lsc', 'rls', 'gls'], default='rls',
                        help="Adjustment strategy to fit the time series. Choose between least squares collocation "
                             "(lsc), robust least squares (rls) and generalized least squares with a power-law + "
                             "white + periodic noise covariance estimated from the residuals (gls)")

    parser.add_argument('-const', '--constraints', nargs='+', default=None, metavar='{json} {function}',
                        help="Constrain fit using json function (ETM) file. Provide list of functions to constrain "
                             "using keywords: poly -> polynomial; per -> periodic; jumps -> mechanical and "
                             "geophysical jumps. Each function has associated arguments to better specify which "
                             "parameters to constrain: poly [p0] [p1] ... [pn] -> include key 'p+degree' to constrain "
                             "where degree = 0 to n depending how many you want to constrain; "
                             "per [f0] [f1] ... [fn] -> include key 'f+number' to constrain a frequency, where number "
                             "is the frequency number in the order that appear in the json; "
                             "jump [date] [j0] [j1] [j2] ... [jn] -> include date in all accepted formats to select "
                             "which jump from the json to use and 'j+number' to constraint each jump component where "
                             "number indicates the parameter number in the order that appear in the json (offset "
                             "is always first)")

    parser.add_argument('-prefit', '--prefit_model', nargs='+', default=None,
                        metavar='{json} {function}',
                        help="Remove model from data using json function (ETM) file. Provide list of functions "
                             "to remove using keywords: poly -> polynomial; per -> periodic; jumps -> mechanical and "
                             "geophysical jumps")

    parser.add_argument('-cova', '--covariance', nargs='+',
                        choices=['arma', 'gaussian'], default=['arma', 49, 200],
                        help="To use with strategy lsc, provide the method to estimate the covariance matrix. "
                             "Choose between Autoregressive Moving Average (arma, default) and gaussian covariance "
                             "function. If arma is used, optionally provide the number of roots for the decomposition "
                             "(49 by default) and the number of points to estimate the AR process (200 by default)")

    parser.add_argument('-fit_win', '--fit_window', nargs='+', metavar='interval',
                        help='Date range to window data fit. Can be specified in yyyy/mm/dd, yyyy_doy '
                             'in pairs for data ranges to be included in the ETM fit. Data outside '
                             'the range will be plotted but not included in the fit')

    parser.add_argument('-no_jump_check', '--no_jump_check', action='store_true', default=False,
                        help="Avoid checking for possible collisions between jumps which can lead to "
                             "unstable systems of equations. Default is to check jump collisions")

    parser.add_argument('-s_score', '--s_score_mag_limit', type=float, default=6.0, metavar='magnitude',
                        help="Limit the s-score search to earthquakes with magnitude >= {magnitude}. Default is 6.0")

    parser.add_argument('-post_back', '--post_seismic_back', type=str, default=None, metavar='years|date',
                        help="How many years (or date) before the start of the time series should the ETM fit "
                             "postseismic transients of M>=7 earthquakes. Default is "
                             f"{ModelingParameters().post_seismic_back_lim // 365} years (the ETM module default)")

    parser.add_argument('-ps_separability', '--postseismic_min_separability', type=float,
                        default=ModelingParameters().postseismic_min_separability,
                        metavar='fraction',
                        help="Drop an earthquake's postseismic term when the station has no data from "
                             "before that event AND less than this fraction of the decay column's "
                             "variance survives removing a constant and a trend over the station's "
                             "own span -- i.e. the column is effectively a straight line, so fitting "
                             "it recovers no postseismic signal while taking an arbitrary share of "
                             "the velocity. An event the station actually observed is never dropped, "
                             "however collinear. Works alongside -post_back, which decides which "
                             "pre-observation events are candidates in the first place. Default "
                             f"{ModelingParameters().postseismic_min_separability:g}; 0 disables the filter.")

    parser.add_argument('-force', '--force_earthquakes', nargs='+', default=[], metavar='event_id',
                        help="Add cherry-picked seismic earthquake (that fall outside of s_score_mag_limit) to the "
                             "list of jump functions to fit (using the USGS event id). Event needs to have an "
                             "s-score > 0 to be considered, even if it has been cherry-picked")

    parser.add_argument('-cond', '--max_condition_number', type=float,
                        default=ValidationRules().max_condition_number, metavar='log10(cond)',
                        help="Maximum acceptable log10 condition number for a jump function. Jump parameters with "
                             "log10(cond) > max_condition_number will get their smallest relaxation value removed. If "
                             "high condition number persists, then the jump will be reduced to POSTSEISMIC-ONLY if "
                             "jump is CO+POSTSEISMIC")

    parser.add_argument('-pdet', '--periodic_detection', choices=['joint', 'stepwise'], default='joint',
                        help="With -lsq gls, how periodic terms are detected in the noise model: joint harmonic fit "
                             "(joint, default) or stepwise grid search (stepwise, the earlier method, kept for "
                             "comparison)")

    parser.add_argument('-snr', '--snr_min', type=float, default=None, metavar='threshold',
                        help="With -lsq gls, SNR threshold of the detection of periodic terms. Default is 8 for the "
                             "joint harmonic fit (where it is also the misfit-ratio threshold of the final check) "
                             "and 7 for the stepwise grid search")

    parser.add_argument('-taper', '--taper_alpha', type=float, default=0.75, metavar='alpha',
                        help="With -lsq gls -pdet joint, Tukey taper applied to the misfit before its FFT in the "
                             "candidate search (spectral leakage/sidelobe control). 0 = no taper, rectangular "
                             "window; 0 < alpha <= 1 = taper fraction (1 = full Hann). Default is 0.75")

    parser.add_argument('-pmin', '--p_min_days', type=float, default=None, metavar='days',
                        help="With -lsq gls -pdet joint, shortest period searched for periodic terms, in days "
                             "(the high-frequency edge of the candidate search band; lower = higher max "
                             "frequency, but also more candidate frequencies tested). Default is the method's own "
                             "(NoiseCovarianceSettings.jhf_p_min)")

    parser.add_argument('-alpha_min', '--signal_alpha_min', type=float, default=1.0, metavar='alpha',
                        help="With -lsq gls, minimum spectral index (alpha, from the 0.5-1.5 power-law basis) kept "
                             "as stochastic signal: the collocation prediction of periodic terms plus power laws "
                             "with alpha >= this value (removable with -rm stoch_s). Power laws with alpha below "
                             "it are stochastic noise instead (white noise is always noise, removable with "
                             "-rm stoch_n). Default is 1.0 (flicker and steeper are signal; white noise and "
                             "flatter power laws are noise)")

    parser.add_argument('-vfac', '--variance_factors', action='store_true', default=False,
                        help="With -lsq gls, also compute the variance factors of the colored and white parts of "
                             "the noise model (costs one n x n triangular inverse per component)")

    parser.add_argument('-xcov', '--cross_covariance', action='store_true', default=False,
                        help="With -lsq gls, fit the power-law cross-spectrum model to the N-E/N-U/E-U parameter "
                             "cross-covariance (Cov(x_i, x_j) = K_i C_ij K_j', the velocity error ellipse and every "
                             "other ETM parameter pair), fitted to the empirical cross-covariance of the step-1 "
                             "residuals at the epochs common to all three components. Reported per ETM parameter in "
                             "each function's 'cross_covar' JSON section. Default: a cheaper borrowed-residual-"
                             "correlation approximation (Cov = r * sigma_i * sigma_j) is reported instead")

    parser.add_argument('-sigma', '--sigma_limit', type=float, default=2.5,
                        help="Number of sigmas for the limit of outlier detection. Default is 2.5 sigma")

    parser.add_argument('-iter', '--max_iterations', type=int, default=10,
                        help="Maximum number of iterations during outlier detection. Default is 10")

    parser.add_argument('-relax', '--default_relax', type=float, nargs='+',
                        default=ModelingParameters().relaxation,
                        help="Relaxation value(s) to use during the fit. Default as defined by the station in "
                             "the database or in the ETM module (0.05 and 1 years)")

    parser.add_argument('-event_relax', '--event_relax', type=str, nargs='+',
                        default=[], metavar='event_id relax1 relax2',
                        help="Override default relaxation values with custom relaxation for specific events without "
                             "modifying the database. If custom database entry exists, this parameter overrides "
                             "the existing configuration")

    parser.add_argument('-plot', '--plot_options', nargs='*',
                        choices=['out', 'hist', 'covariance', 'ellipses', 'missing', 'residuals', 'no-model',
                                'no-plots'],
                        default=[],
                        help="Plotting options: "
                             "out -> plot right panel with the outliers marked in cyan; "
                             "hist -> plot additional file with histograms of residuals; "
                             "covariance -> plot additional file with the noise model diagnostics (fit to the "
                             "empirical covariance and detection of periodic terms; -lsq gls only, forces the "
                             "computation of the ETM); also plots a second file with the N-E/N-U/E-U "
                             "cross-covariance diagnostics (empirical cross-covariance fit and alpha_x grid search) "
                             "wherever -xcov produced one; "
                             "ellipses -> plot the velocity error ellipse of each component pair (N-E, N-U, E-U): "
                             "the borrowed-residual-correlation ellipse always, plus the power-law cross-spectrum "
                             "ellipse too wherever -xcov produced one (forces the computation of the ETM); "
                             "residuals -> show only residuals (remove all ETM functions); "
                             "missing -> show missing solution days as magenta lines in the plot "
                             "(only visible with -out activated); "
                             "no-model -> plot time series without plotting the fitted model (parameters are still estimated); "
                             "no-plots -> to use for querying, do not produce plots but estimate parameters")

    parser.add_argument('-dir', '--directory', type=str, default='production/',
                        help="Directory to save the time series PNG files. If not specified, "
                             "files will be saved in the production directory")

    parser.add_argument('-json', '--json',
                        choices=['dmx', 'obs', 'raw', 'mod'], nargs='*', default=None,
                        help="Export ETM to JSON. By default the json will contain the "
                             "station metadata and the functions fit by the ETM (with "
                             "parameters and sigmas). Append additional output options: "
                             "dmx (design matrix), obs (observations), raw (raw results), "
                             "mod (model)")

    parser.add_argument('-gui', '--interactive', action='store_true',
                        help="Interactive mode: allows to zoom and view the plot interactively")

    parser.add_argument('-rm', '--remove', nargs='+',
                        choices=['poly', 'per', 'jumps', 'stoch', 'stoch_s', 'stoch_n'], default=None,
                        help="Remove components from model and time series before plotting. Options are: "
                             "poly -> polynomial; per -> periodic; jumps -> mechanical and geophysical jumps; "
                             "stoch -> full stochastic component (signal + noise), leaving only the "
                             "deterministic model, if adjustment strategy is lsc or gls; "
                             "stoch_s -> stochastic signal only (the collocation-predicted periodic/correlated "
                             "part; leaves the noise scatter in); "
                             "stoch_n -> stochastic noise only (whatever is left in the residuals after the "
                             "signal; leaves the signal in). "
                             "If no arguments are given, then all components are removed (same output as "
                             "residuals mode)")

    parser.add_argument('-plot_win', '--plot_window', nargs='+', metavar='interval',
                        default=[],
                        help='Date range to window plot. Can be specified in yyyy/mm/dd, yyyy_doy or as a single '
                             'integer value (N) which shall be interpreted as last epoch minus N days')

    parser.add_argument('-lang', '--language', type=str, default='eng',
                        help="Change the language of the plots. Default is English. "
                        "Use SPA to select Spanish. To add more languages, "
                        "include the ISO 639-1 code in etm_config")

    parser.add_argument('-file', '--filename', type=str, default=None,
                        help="Obtain data from an external source (filename, json or text format). This name accepts "
                             "variables for {net} and {stn} to specify more than one file based on a list of "
                             "stations. If a single file is used (no variables), then only the first station "
                             "is processed. File column format should be specified with -format (required) "
                             "unless files are in json format")

    parser.add_argument('-meta', '--metadata_filename', type=str, default=None,
                        help="Obtain metadata from an external source (igs log, NGL, station info). This name accepts "
                             "variables for {net} and {stn} to specify more than one file based on a list of "
                             "stations.")

    parser.add_argument('-format', '--format', nargs='+', type=str,
                        default=('na', 'na', 'fyear', 'x', 'y', 'z'),
                        help="To be used together with --filename. Specify order of the fields as found in the input "
                             "file. Format strings are gpsWeek, gpsWeekDay, year, doy, fyear, month, day, mjd, "
                             "x, y, z, na. Use 'na' to specify a field that should be ignored. If fields to be ignored "
                             "are at the end of the line, then there is no need to specify those. Default is "
                             "na na fyear x y z")

    parser.add_argument('-kmz', '--kmz', nargs=1, type=str, default=None,
                        help="To be used together with --filename and --format. Do not fetch station metadata from "
                             "the database but rather use the provided kmz/kml file to obtain station coordinates "
                             "and other relevant metadata. When using this option, the station list is ignored and "
                             "only one station is processed.")

    parser.add_argument('-fit_auto', '--fit_auto_jumps', nargs=1,
                        choices=['angry', 'dbscan'], default=[None],
                        help="Fit unmodeled but automatically detected jumps. "
                             "Choose between two algorithms: angry (used and provided by JPL) and dbscan")

    parser.add_argument('-q', '--query', nargs='*',
                        metavar='{type}', default=[],
                        help='Specify "model" or "solution" to get the '
                             'ETM value or the value of the daily solution (if exists). '
                             'Append "vel" and "per" after model or solution to also include the velocity and '
                             'seasonal (periodic) components. Append "extrapolate" if you want a coordinate estimate '
                             'before of after the data span of the station (default is do not extrapolate). '
                             'Specify the date/dates of the desired output coordinates. '
                             'Output is in XYZ.')

    parser.add_argument('-no_save', '--no_save_database', action='store_true', default=False,
                        help="Do not fetch / save ETM solution from / to database")

    parser.add_argument('-p', '--parallel', action='store_true', default=False,
                        help="Run in parallel using available cluster nodes. "
                             "Requires gnss_data.cfg in the working directory. "
                             "Incompatible with --interactive.")

    parser.add_argument('-verbosity', '--verbosity',
                        choices=['quiet', 'info', 'debug'], default='info',
                        help="Determine how detailed the execution messages should be. "
                             "Default is 'info'")

    add_version_argument(parser)

    args = parser.parse_args()

    if args.parallel and args.interactive:
        print(' >> ERROR: --parallel and --interactive are incompatible. Exiting.')
        sys.exit(1)

    cnn = dbConnection.Cnn('gnss_data.cfg', write_cfg_file=True)

    setup_etm_logging(level=VERBOSITY_MAP[args.verbosity])
    # Swap the StreamHandler for a tqdm-aware one so progress bar isn't overwritten.
    # setup_etm_logging's "if not handlers" guard also prevents serial workers
    # (same process) from re-adding a StreamHandler on their own setup_etm_logging call.
    _etm_logger = logging.getLogger('geode.etm')
    _etm_logger.handlers.clear()
    _h = TqdmLoggingHandler()
    _h.setFormatter(logging.Formatter(' -- %(message)s'))
    _etm_logger.addHandler(_h)

    from_kmz = False
    if args.stnlist[0].endswith(('kmz', 'kml')):
        # user selected database override
        stnlist = read_kml_or_kmz(cnn, args.stnlist[0], args.metadata_filename,
                                  args.s_score_mag_limit, args.filename, args.format)

        print(' >> Station from kml/kmz file %s' % args.stnlist[0], file=sys.stderr)
        print_columns([stationID(item) for item in stnlist])
        from_kmz = True
    else:
        stnlist = process_stnlist(cnn, args.stnlist)

    plot_dates = process_plot_dates(args)

    # Resolve to absolute path so parallel workers (which cd to /tmp/dispy/...) write to the right place
    args.directory = os.path.abspath(args.directory) + os.sep
    if args.filename:
        args.filename = os.path.abspath(args.filename)

    from geode import pyJobServer, pyOptions

    if args.interactive:
        matplotlib.use('TkAgg')

    Config = pyOptions.ReadOptions('gnss_data.cfg')
    Config.run_parallel = args.parallel

    args_dict = vars(args).copy()
    args_dict['_plot_dates'] = plot_dates
    args_dict['_fit_dates'] = process_fit_dates(args)

    JobServer = pyJobServer.JobServer(Config,
                                     check_archive=False,
                                     check_executables=False,
                                     check_atx=False)

    pbar = tqdm(desc='%-30s' % ' >> Processing ETM',
                total=len(stnlist), ncols=160, disable=None)

    JobServer.create_cluster(process_etm_station, (), callback_etm_plot, pbar,
                             modules=('geode.dbConnection',
                                      'geode.etm.core.etm_engine',
                                      'geode.etm.core.etm_config',
                                      'geode.etm.core.type_declarations',
                                      'geode.etm.data.solution_data',
                                      'geode.etm.core.data_classes',
                                      'geode.etm.etm_functions.polynomial',
                                      'geode.etm.etm_functions.periodic',
                                      'geode.etm.etm_functions.jumps',
                                      'geode.etm.core.logging_config',
                                      'geode.Utils',
                                      'geode.pyDate',
                                      'numpy'))

    for stn in stnlist:
        net  = stn['network_code'] if from_kmz else stn['NetworkCode']
        stnm = stn['station_code'] if from_kmz else stn['StationCode']
        tqdm.write(' >> About to process %s.%s' % (net, stnm))
        JobServer.submit(stn, args_dict, from_kmz)

    JobServer.wait()
    pbar.close()

    if etm_query_results:
        for result in etm_query_results:
            print(result, end='')

    JobServer.close_cluster()


if __name__ == '__main__':
    main()
