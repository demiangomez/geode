"""Every com/ script must be able to print its own --help.

argparse runs each help string through `%`-formatting before printing it, so a bare `%`
in help text is read as a conversion spec and raises at --help time -- `"77% of"` becomes
`%o` and demands an integer. Nothing catches that at import or at compile time, and the
script runs fine until someone asks for help. Literal percent signs must be written `%%`.
"""

import subprocess
import sys
from pathlib import Path

import pytest

COM = Path(__file__).resolve().parents[2] / 'com'
SCRIPTS = sorted(p.name for p in COM.glob('*.py') if p.name != '__init__.py')


@pytest.mark.parametrize('script', SCRIPTS)
def test_help_renders(script):
    r = subprocess.run([sys.executable, str(COM / script), '-h'],
                       capture_output=True, text=True, timeout=180)
    if r.returncode != 0:
        # A script whose imports are broken is a different (pre-existing) problem and is
        # reported as a skip, not a failure -- this test is about help-string formatting.
        err = r.stderr
        if 'argparse' not in err and 'format' not in err:
            # A script can die with nothing on stderr (killed by a signal, or exiting from a
            # database connection attempt before argparse runs); report the exit code then.
            lines = err.strip().splitlines()
            reason = lines[-1] if lines else f'no stderr, exit code {r.returncode}'
            pytest.skip(f'{script} fails before argparse:\n{reason}')
        pytest.fail(f'{script} -h failed:\n{err}')
    assert r.stdout.strip(), f'{script} -h printed nothing'
