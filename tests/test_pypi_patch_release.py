"""Execute the actual isolated upload guard against bounded fake index states."""
import contextlib
import hashlib
import io
import json
import os
from pathlib import Path
import tempfile
import textwrap
from unittest.mock import patch
import urllib.error
import zipfile

import pytest

WORKFLOW = Path(__file__).resolve().parents[1] / '.github/workflows/publish-pypi.yml'
BASELINE = {
    'info': {'name': 'metrolith', 'version': '4.0.1'},
    'urls': [
        {'filename': 'metrolith-4.0.1-py3-none-any.whl', 'yanked': False, 'digests': {'sha256': 'f4e62135b24aa1c3a932776844e960a76e66b10133f16af3570980f8fe29172d'}},
        {'filename': 'metrolith-4.0.1.tar.gz', 'yanked': False, 'digests': {'sha256': '002468f5663b019251e09ce8cdfb68242efd46520519c06f2ca1c73b2939ff7f'}},
    ],
}


@pytest.mark.parametrize('fault', [None, 'existing_version', 'index_500', 'missing_baseline',
                                  'wrong_baseline', 'wrong_source', 'wrong_run', 'wrong_attempt',
                                  'wrong_version', 'wrong_manifest', 'changed_wheel', 'extra_file',
                                  'changed_checksums', 'wrong_repository', 'yanked_baseline',
                                  'duplicate_baseline', 'redirected_404', 'wrong_metadata',
                                  'unverified_smoke', 'same_size_mutation'])
def test_publication_guard(fault):
    text = WORKFLOW.read_text(encoding='utf-8').split('\n  publish:\n', 1)[1]
    code = textwrap.dedent(text.split("python3 -I - <<'PY'\n", 1)[1].split('\n          PY', 1)[0])
    # Exercise the actual guard even with Python assertions compiled out.
    program = compile(code, str(WORKFLOW), 'exec', optimize=2)
    with tempfile.TemporaryDirectory() as temporary, contextlib.chdir(temporary):
        root = Path('.')
        dist = root / 'dist'
        dist.mkdir()
        wheel = dist / 'metrolith-4.1.0-py3-none-any.whl'
        with zipfile.ZipFile(wheel, 'w') as archive:
            version = '4.0.1' if fault == 'wrong_metadata' else '4.1.0'
            archive.writestr('metrolith-4.1.0.dist-info/METADATA', f'Name: metrolith\nVersion: {version}\n')
        (dist / 'metrolith-4.1.0.tar.gz').write_bytes(b'bounded guard fixture')
        artifacts = [{'filename': p.name, 'size_bytes': p.stat().st_size,
                      'sha256': hashlib.sha256(p.read_bytes()).hexdigest()} for p in sorted(dist.iterdir())]
        manifest = {'source_sha': 'a' * 40, 'run_id': '123', 'run_attempt': '1',
                    'project': 'metrolith', 'version': '4.1.0', 'artifacts': artifacts,
                    'repository': 'AliSajedifar/metrolith',
                    'checks': {key: 'passed' for key in ('strict_twine', 'focused_regressions',
                                                         'installed_wheel_smoke', 'research_smoke')}}
        if fault == 'unverified_smoke':
            manifest['checks']['research_smoke'] = 'skipped'
        for name, value in [('source', 'source_sha'), ('run', 'run_id'), ('attempt', 'run_attempt'),
                            ('version', 'version'), ('repository', 'repository')]:
            if fault == 'wrong_' + name:
                manifest[value] = 'wrong'
        data = json.dumps(manifest).encode()
        (root / 'candidate-manifest.json').write_bytes(data)
        sums = ''.join(f"{a['sha256']}  dist/{a['filename']}\n" for a in artifacts)
        (root / 'SHA256SUMS').write_text(sums, encoding='ascii')
        env = {'EXPECTED_MANIFEST_SHA256': hashlib.sha256(data).hexdigest(),
               'SOURCE_SHA': 'a' * 40, 'GITHUB_RUN_ID': '123', 'GITHUB_RUN_ATTEMPT': '1'}
        if fault == 'wrong_manifest': env['EXPECTED_MANIFEST_SHA256'] = '0' * 64
        if fault == 'changed_wheel': wheel.write_bytes(b'changed')
        if fault == 'same_size_mutation':
            wheel.write_bytes(b'X' + wheel.read_bytes()[1:])
        if fault == 'extra_file': (dist / 'extra.whl').write_bytes(b'extra')
        if fault == 'changed_checksums': (root / 'SHA256SUMS').write_text('wrong', encoding='ascii')

        def urlopen(url, timeout):
            assert timeout == 30
            if url.endswith('/4.0.1/json'):
                if fault == 'missing_baseline': raise urllib.error.HTTPError(url, 404, 'missing', {}, None)
                baseline = json.loads(json.dumps(BASELINE))
                if fault == 'wrong_baseline': baseline['urls'][0]['digests']['sha256'] = '0' * 64
                if fault == 'duplicate_baseline':
                    baseline['urls'].append(baseline['urls'][0])
                if fault == 'yanked_baseline':
                    baseline['urls'][0]['yanked'] = True
                return io.BytesIO(json.dumps(baseline).encode())
            assert url == 'https://pypi.org/pypi/metrolith/4.1.0/json'
            if fault == 'redirected_404':
                raise urllib.error.HTTPError(url + 'other', 404, 'redirect', {}, None)
            if fault == 'existing_version': return io.BytesIO(b'{}')
            raise urllib.error.HTTPError(url, 500 if fault == 'index_500' else 404, 'fixture', {}, None)

        with patch.dict(os.environ, env), patch('urllib.request.urlopen', side_effect=urlopen):
            if fault is None:
                exec(program, {})
            else:
                with pytest.raises((RuntimeError, urllib.error.HTTPError)):
                    exec(program, {})
