"""
Installing the tide model the native ocean loading needs: where it comes from, what is missing, and
its conversion into a model directory.
"""

import hashlib
import importlib.util
import os
import shutil
import tempfile
import zipfile

from .grids import CONSTITUENTS, TideModel

# a folder of its own: package builds and git take the files of data/, not this one
INSTALLED = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'data', 'tides')

FILES = ('tides.npy', 'tides.npz')      # the .npz goes last: it marks a complete model
NOTICE = 'NOTICE.txt'

# The published model, for OceanLoading.py -download. None until it is published: see "Publishing the
# ocean tide model" in knowledge/workflows.md. The address must give the file itself, not a web page.
DOWNLOAD_URL = None
DOWNLOAD_SHA256 = None

LICENCE = 'https://www.aviso.altimetry.fr/fileadmin/documents/data/License_Aviso.pdf'
CREDIT = {
    'FES2014b': 'FES2014 was produced by Noveltis, Legos and CLS and distributed by Aviso+, with support from Cnes '
                '(https://www.aviso.altimetry.fr/).',
    'FES2022b': 'The FES2022 Tide product was funded by CNES, produced by LEGOS, NOVELTIS and CLS and made freely '
                'available by AVISO.',
}
NOTICE_TEXT = """\
Ocean tide model for GeoDE (geode.otl), adapted from %(name)s

%(credit)s
Licensor: CNES. AVISO License Agreement: %(licence)s

This is a modified version of the original product, not the product itself:
- only the tide heights of %(constituents)s
- amplitude and phase converted to complex numbers in metres, single precision
- a uniform layer removed from each constituent, so that it carries no net water mass
- dry nodes next to the coast filled with the tide of the nearest wet one, for interpolation only
The files are read by GeoDE and are not a substitute for the original, available from AVISO+.
Neither CNES nor AVISO endorses this version. It is provided as is, without warranty.
"""

STEPS = """\
Installation steps (once per installation; GeoDE does not include the tide model):

 1. Create an AVISO+ account and accept its licence:
      https://www.aviso.altimetry.fr/en/data/data-access/registration-form.html
 2. With that account's user and password, download ocean_tide.tar.xz (1.9 GB) from
      https://tds-odatis.aviso.altimetry.fr/thredds/fileServer/dataset-auxiliary-fes-tide-model/fes2014_elevations_and_load/fes2014b_elevations/ocean_tide.tar.xz
    or, with an FTP client, from ftp-access.aviso.altimetry.fr, folder fes2014b_elevations.
    Not the "extrapolated" folder, the load tide or the currents.
 3. Extract it (tar -xJf ocean_tide.tar.xz). One directory must hold these files:
      %s
 4. On one machine, install h5py (pip install h5py). It is not needed afterwards.
 5. Build the model. It takes about 1.5 GB and goes into the GeoDE installation folder:
      OceanLoading.py -build FES_DIR
 6. Check it against stations whose coefficients came from the OSO service:
      OceanLoading.py -stn igs.all -compare
 7. On every other machine that will compute coefficients, copy the model into its GeoDE
    installation. MODEL_DIR is a copy of, or a shared path to, the folder that step 5 printed:
      OceanLoading.py -install MODEL_DIR
    The files of steps 2 and 3 can then be deleted.

Repeat step 7 after recreating the Python environment. To keep the model elsewhere, such as a shared
disk, add -model DIR to any of these commands.
""" % ' '.join(c + '.nc' for c in CONSTITUENTS)

if DOWNLOAD_URL:
    STEPS = """\
Download the tide model that GeoDE publishes (once per installation, about 1.5 GB):

      OceanLoading.py -download

To build it from the original files instead:

""" + STEPS


class OTLInstallError(Exception):
    """Something external is missing. The message says what, and which step provides it."""


def check_model(path):
    """Raise OTLInstallError unless path holds a complete model."""
    missing = [f for f in FILES if not os.path.isfile(os.path.join(path, f))]
    if missing:
        raise OTLInstallError('%s is not a complete ocean loading model, it lacks: %s (step 5, or step 7 if it was '
                              'built on another machine)' % (path, ', '.join(missing)))


def check_build(fes):
    """Raise OTLInstallError listing everything the build is missing, before any of it starts."""
    problems = []
    missing = [c + '.nc' for c in CONSTITUENTS if not os.path.isfile(os.path.join(fes, c + '.nc'))]
    if missing:
        problems.append('%s lacks the tide files: %s (steps 1 to 3)' % (fes, ' '.join(missing)))
    if importlib.util.find_spec('h5py') is None:
        problems.append('the Python package h5py is not installed (step 4)')
    if problems:
        raise OTLInstallError('\n'.join(problems))


def build_model(fes, path, name, progress=print):
    """Convert the AVISO files in fes into the model directory path."""
    check_build(fes)
    _writable(path)
    heights = {}
    for c in CONSTITUENTS:
        progress('Reading %s' % c)
        heights[c] = TideModel.read_fes(fes, c)
    progress('Writing the tide model')
    TideModel.build(path, name, heights)
    with open(os.path.join(path, NOTICE), 'w') as f:
        f.write(NOTICE_TEXT % {'name': name, 'licence': LICENCE,
                               'constituents': ', '.join(c.upper() for c in CONSTITUENTS),
                               'credit': CREDIT.get(name, '%s is distributed by Aviso+ '
                                                          '(https://www.aviso.altimetry.fr/).' % name)})


def _writable(path):
    """Create path; raise OTLInstallError if this user cannot write in it."""
    try:
        os.makedirs(path, exist_ok=True)
    except OSError as e:
        raise OTLInstallError('cannot create %s: %s. Use -model DIR to keep the model elsewhere'
                              % (path, e.strerror)) from e
    if not os.access(path, os.W_OK):
        raise OTLInstallError('no permission to write in %s. Use -model DIR to keep the model elsewhere' % path)


def _need_space(path, need):
    free = shutil.disk_usage(path).free
    if free < need:
        raise OTLInstallError('%s needs %.1f GB and only %.1f GB are free' % (path, need / 1e9, free / 1e9))


def _put_in_place(staging, path):
    for f in (NOTICE,) + FILES:
        if os.path.exists(os.path.join(staging, f)):
            os.replace(os.path.join(staging, f), os.path.join(path, f))


def install_model(source, path=INSTALLED):
    """Copy a model built elsewhere into path, replacing the one there only once the copy is complete."""
    check_model(source)
    if os.path.realpath(source) == os.path.realpath(path):
        raise OTLInstallError('%s is already the installed model' % source)
    _writable(path)
    present = [f for f in (NOTICE,) + FILES if os.path.exists(os.path.join(source, f))]
    _need_space(path, sum(os.path.getsize(os.path.join(source, f)) for f in present))
    with tempfile.TemporaryDirectory(dir=path) as staging:
        for f in present:
            shutil.copyfile(os.path.join(source, f), os.path.join(staging, f))
        _put_in_place(staging, path)


def _sha256(path):
    digest = hashlib.sha256()
    with open(path, 'rb') as f:
        for block in iter(lambda: f.read(1 << 20), b''):
            digest.update(block)
    return digest.hexdigest()


def package_model(path, output):
    """Write the model and its licence notice to one zip file to publish. Returns its SHA-256."""
    check_model(path)
    if not os.path.isfile(os.path.join(path, NOTICE)):
        raise OTLInstallError('%s has no %s with the credit the AVISO licence asks for: build the model again'
                              % (path, NOTICE))
    with zipfile.ZipFile(output, 'w', zipfile.ZIP_DEFLATED) as z:
        for f in (NOTICE,) + FILES:
            z.write(os.path.join(path, f), f)
    return _sha256(output)


def download_model(path=INSTALLED, url=None, sha256=None, progress=print):
    """Download the published model into path. A file that does not match its checksum is discarded."""
    import requests

    url, sha256 = url or DOWNLOAD_URL, sha256 or DOWNLOAD_SHA256
    if not url or not sha256:
        raise OTLInstallError('this version of GeoDE has no published tide model to download: build it with the '
                              'steps below')
    _writable(path)
    with tempfile.TemporaryDirectory(dir=path) as staging:
        package = os.path.join(staging, 'model.zip')
        try:
            with requests.get(url, stream=True, timeout=60) as r:
                r.raise_for_status()
                size = int(r.headers.get('Content-Length', 0))
                _need_space(path, size)
                done, shown = 0, 0
                with open(package, 'wb') as f:
                    for block in r.iter_content(1 << 20):
                        f.write(block)
                        done += len(block)
                        if size and done * 10 // size > shown:
                            shown = done * 10 // size
                            progress('Downloaded %d%% of %.0f MB' % (shown * 10, size / 1e6))
        except requests.RequestException as e:
            raise OTLInstallError('the download failed: %s' % e) from e
        if _sha256(package) != sha256.lower():
            raise OTLInstallError('the file downloaded from %s is not the published model (its checksum differs). '
                                  'Nothing was installed' % url)
        with zipfile.ZipFile(package) as z:
            _need_space(path, sum(z.getinfo(f).file_size for f in (NOTICE,) + FILES))
            for f in (NOTICE,) + FILES:
                z.extract(f, staging)
        _put_in_place(staging, path)
