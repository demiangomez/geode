"""Run the com/ scripts from the tests."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
COM = REPO / 'com'


def run_com_script(script, *args, timeout=300):
    """Run com/<script> in a new interpreter, against the geode package of this checkout.

    Python puts the script's own folder (com/) in sys.path, not the repository root, so without PYTHONPATH the
    script finds geode only if it is installed (it is not in CI), and that may be another checkout.

    It runs in an empty temporary folder: some scripts open the database before they parse the arguments, and that
    writes a template gnss_data.cfg in the current folder (or connects to the database of the one that is there).
    """
    env = dict(os.environ)
    env['PYTHONPATH'] = os.pathsep.join(p for p in (str(REPO), env.get('PYTHONPATH')) if p)
    with tempfile.TemporaryDirectory() as cwd:
        return subprocess.run([sys.executable, str(COM / script), *args],
                              capture_output=True, text=True, timeout=timeout, env=env, cwd=cwd)
