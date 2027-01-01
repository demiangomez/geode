#!/usr/bin/env python
"""
Project: Geodetic Database Engine (GeoDE)

Ocean tide loading coefficients, from either of two sources:

- computed natively, by convolving a FES tide model with a load Green's function. See
  knowledge/decisions/0028-native-otl-convolution.md. Only -update writes them to the database.
- the OSO web service: -request writes the station lists to submit and -import stores its reply.
"""

import argparse
import os
import re
import sys

import numpy as np

from geode import pyOptions
from geode.Utils import (UtilsException, add_version_argument, file_readlines, file_write, import_blq,
                         process_stnlist, stationID)
from geode.otl import CONSTITUENTS, OceanMask, OceanTideLoading, TideModel, format_blq, parse_blq
from geode.otl.install import (DOWNLOAD_URL, INSTALLED, STEPS, OTLInstallError, build_model, check_model,
                               download_model, install_model, package_model)

REQUEST_SIZE = 99       # the OSO service takes up to 100 stations per job

REQUEST_NOTES = """\
Submit each file at http://holt.oso.chalmers.se/loading/ with these options:
   ocean tide model FES2014b, vertical and horizontal displacements, Green's function PREM (mc00egbc),
   output format BLQ, and NO correction for the centre of mass motion (CMC).
Save the replies and store them with OceanLoading.py -import FILE"""


def write_requests(cnn, stations=None):
    """Write otl_N.list files with the stations that still have the FES2004 coefficients of grdtab (HARPOS format)."""
    where = ''
    if stations:
        where = 'AND "NetworkCode" || \'.\' || "StationCode" IN (%s) ' % ','.join("'%s'" % stationID(s) for s in stations)
    rows = cnn.query('SELECT * FROM stations WHERE "NetworkCode" NOT LIKE \'?%%\' AND "Harpos_coeff_otl" LIKE '
                     '\'%%HARPOS%%\' ' + where + 'ORDER BY "NetworkCode", "StationCode"').dictresult()
    lines = ['%-24s %16.3f%16.3f%16.3f' % (r['NetworkCode'] + '_' + r['StationCode'],
                                           float(r['auto_x']), float(r['auto_y']), float(r['auto_z'])) for r in rows]
    files = []
    for i in range(0, len(lines), REQUEST_SIZE):
        files.append('otl_%i.list' % len(files))
        file_write(files[-1], '\n'.join(lines[i:i + REQUEST_SIZE]))
    print(' >> %d stations without FES2014b coefficients' % len(lines))
    if files:
        print(' >> Wrote %s\n\n%s' % (', '.join(files), REQUEST_NOTES))


def import_reply(cnn, filename):
    """Store the coefficients of a BLQ file returned by the OSO service."""
    blq = ''.join(file_readlines(filename))
    # import_blq labels everything as CMC: NO, whatever the file says
    if re.search(r'CMC:\s*YES', blq):
        sys.exit(' -- %s has the centre of mass correction applied (CMC: YES) and GeoDE stores coefficients without '
                 'it. Nothing was imported: request it again with CMC off.' % filename)
    try:
        records = import_blq(blq)
    except UtilsException as e:
        sys.exit(' -- %s: %s' % (filename, e))
    if not records:
        sys.exit(' -- %s has no stations named network_station' % filename)
    for r in records:
        key = {'NetworkCode': r['NetworkCode'], 'StationCode': r['StationCode']}
        if not cnn.query('SELECT "StationCode" FROM stations WHERE "NetworkCode" = \'%(NetworkCode)s\' AND '
                         '"StationCode" = \'%(StationCode)s\'' % key).dictresult():
            print(' -- %s is not in the database' % stationID(r))
            continue
        print(' >> Updating OTL for %s' % stationID(r))
        cnn.update('stations', {'Harpos_coeff_otl': r['otl']}, **key)


def main():
    parser = argparse.ArgumentParser(description='Compute ocean tide loading coefficients from a tide model, or '
                                                 'request them from the OSO service and import its replies',
                                     epilog=STEPS, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('-model', metavar='DIR',
                        help='Directory of the tide model (default: otl_path of gnss_data.cfg, or else the GeoDE '
                             'installation folder, %s)' % INSTALLED)
    source = parser.add_mutually_exclusive_group()
    source.add_argument('-request', action='store_true',
                        help='Write the station lists (otl_N.list) to submit to the OSO service, for the stations '
                             'that still have FES2004 coefficients. Use -stn to limit them.')
    source.add_argument('-import', dest='import_file', metavar='BLQ_FILE',
                        help='Store in the database the coefficients of a BLQ file returned by the OSO service')
    source.add_argument('-download', action='store_true',
                        help='Download the tide model published for GeoDE and install it'
                             + ('' if DOWNLOAD_URL else ' (not published yet)'))
    source.add_argument('-package', metavar='ZIP_FILE',
                        help='For GeoDE maintainers: write the installed model to a file to publish for -download')
    source.add_argument('-build', metavar='FES_DIR',
                        help='Build the model from the AVISO ocean_tide NetCDF files in FES_DIR '
                             '(m2.nc, s2.nc...). See the installation steps below.')
    source.add_argument('-install', metavar='MODEL_DIR',
                        help='Copy a model already built in MODEL_DIR into the GeoDE installation folder (or -model)')
    parser.add_argument('-name', default='FES2014b', help='Name of the tide model being built (default: %(default)s)')
    parser.add_argument('-stn', '--stations', nargs='+', help='Stations to compute (GeoDE station list syntax)')
    output = parser.add_mutually_exclusive_group()
    output.add_argument('-update', action='store_true',
                        help='Store the coefficients in the database, for the stations of -stn that have none or '
                             'have those of grdtab (FES2004). Stations with BLQ coefficients are not changed.')
    output.add_argument('-compare', action='store_true',
                        help='Print the largest difference with the BLQ coefficients stored in the database, per '
                             'station, instead of the coefficients')
    output.add_argument('-out', metavar='FILE', help='Write the BLQ records to FILE instead of the screen')
    add_version_argument(parser)
    args = parser.parse_args()
    if args.update and not args.stations:
        parser.error('-update needs -stn')
    if args.model is None:
        # where the programs that create stations look for it
        args.model = (pyOptions.ReadOptions('gnss_data.cfg').options['otl_path']
                      if os.path.isfile('gnss_data.cfg') else None) or INSTALLED

    if args.request or args.import_file:
        from geode import dbConnection

        cnn = dbConnection.Cnn('gnss_data.cfg')
        if args.import_file:
            import_reply(cnn, args.import_file)
        else:
            write_requests(cnn, process_stnlist(cnn, args.stations) if args.stations else None)
        return

    try:
        if args.build:
            build_model(args.build, args.model, args.name, lambda message: print(' >> ' + message))
        if args.download:
            download_model(args.model, progress=lambda message: print(' >> ' + message, flush=True))
        if args.package:
            print(' >> Wrote %s\n    SHA-256 %s' % (args.package, package_model(args.model, args.package)))
            return
        if args.install:
            print(' >> Copying %s' % args.install)
            install_model(args.install, args.model)
        check_model(args.model)
    except OTLInstallError as e:
        sys.exit(' -- %s\n\n%s' % (e, STEPS))
    if not args.stations:
        print(' >> %s is ready to use' % args.model)
        return

    from geode import dbConnection

    cnn = dbConnection.Cnn('gnss_data.cfg')
    tides = TideModel(args.model)
    missing = set(CONSTITUENTS) - set(tides.constituents)
    if missing:
        parser.error('the tide model lacks %s' % ', '.join(sorted(missing)))
    order = [tides.constituents.index(c) for c in CONSTITUENTS]
    loading = OceanTideLoading(tides, OceanMask())

    records, worst = [], []
    for stn in process_stnlist(cnn, args.stations):
        row = cnn.query_float('SELECT * FROM stations WHERE "NetworkCode" = \'%s\' AND "StationCode" = \'%s\''
                              % (stn['NetworkCode'], stn['StationCode']), as_dict=True)[0]
        if row['lat'] is None or row['lon'] is None:
            print(' -- %s has no coordinates' % stationID(stn))
            continue
        if args.update and (row['Harpos_coeff_otl'] or '').startswith('$$'):
            continue
        d = loading.displacement(row['lat'], row['lon'])[order]
        if not args.compare:
            records.append(format_blq(stn['StationCode'], row['lat'], row['lon'], row['height'] or 0, d,
                                      CONSTITUENTS, tides.name))
            if args.update:
                cnn.update('stations', {'Harpos_coeff_otl': records[-1]}, NetworkCode=stn['NetworkCode'],
                           StationCode=stn['StationCode'])
                print(' >> Updated OTL for %s' % stationID(stn))
            continue
        try:
            stored = parse_blq(row['Harpos_coeff_otl'] or '')
        except ValueError:
            print(' -- %s has no BLQ coefficients to compare with' % stationID(stn))
            continue
        diff = np.abs(d - stored) * 1000
        worst.append(diff.max(axis=0))
        c, k = np.unravel_index(diff.argmax(), diff.shape)
        print(' %s  max diff [mm] U %5.2f E %5.2f N %5.2f  (worst: %s %s)'
              % ((stationID(stn),) + tuple(diff.max(axis=0)) + (CONSTITUENTS[c].upper(), 'UEN'[k])))

    if worst:
        print(' >> %d stations; 50th/95th percentile of the max diff [mm]: U %.2f/%.2f E %.2f/%.2f N %.2f/%.2f'
              % ((len(worst),) + tuple(np.percentile(worst, [50, 95], axis=0).T.ravel())))
    if args.update:
        print(' >> %d stations updated, the others already had BLQ coefficients' % len(records))
    elif records:
        text = '\n'.join(records) + '\n'
        file_write(args.out, text) if args.out else print(text)


if __name__ == '__main__':
    main()
