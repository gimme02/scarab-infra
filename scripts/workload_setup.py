"""SCI-managed preparation of native SPEC2017, SPEC2026 and GAPBS applications."""
import fcntl
import getpass
import hashlib
import json
import os
import re
import subprocess
from datetime import datetime, timezone
from pathlib import Path


def validate(d):
    if d.get('descriptor_type') != 'workload_setup':
        raise ValueError('Expected descriptor_type=workload_setup')
    if d.get('workload') not in ('spec2017', 'spec2026', 'gapbs'):
        raise ValueError('Supported workloads: spec2017, spec2026, gapbs')
    if not re.fullmatch(r'[A-Za-z0-9_-]+', d.get('experiment', '')):
        raise ValueError('Invalid experiment name')
    for key in ('root_dir', 'application_dir'):
        path = Path(d[key])
        if not path.is_absolute() or len(path.parts) < 4:
            raise ValueError('Use a dedicated absolute ' + key)
    phase = d.get('phase', 'all')
    phases = {'spec2017': ('all', 'inputs'), 'spec2026': ('all', 'install', 'build'), 'gapbs': ('all',)}
    if phase not in phases[d['workload']]:
        raise ValueError('Unsupported preparation phase for ' + d['workload'])
    jobs = d.get('jobs', 6)
    if isinstance(jobs, bool) or not isinstance(jobs, int) or not 1 <= jobs <= 16:
        raise ValueError('jobs must be an integer from 1 to 16')
    if d['workload'] in ('spec2017', 'spec2026') and phase in ('all', 'install'):
        src = Path(d['source_dir'])
        if not src.is_absolute() or not (src / 'install.sh').is_file():
            raise ValueError('source_dir must be the extracted SPEC ISO')
    return jobs


def status_path(d):
    return Path(d['root_dir']) / 'notes' / d['experiment'] / 'status.json'


def show_status(d):
    p = status_path(d)
    print(p.read_text() if p.is_file() else json.dumps({'state':'not_started'}))


def run(d, repo, build_image):
    jobs = validate(d)
    app = Path(d['application_dir']); app.mkdir(parents=True, exist_ok=True)
    path = status_path(d); path.parent.mkdir(parents=True, exist_ok=True)
    now = lambda: datetime.now(timezone.utc).isoformat()
    record = dict(experiment=d['experiment'], workload=d['workload'],
                  application_dir=str(app), state='preparing_image', started_at=now(),
                  descriptor_sha256=hashlib.sha256(json.dumps(d,sort_keys=True).encode()).hexdigest())
    def write():
        tmp = path.with_suffix('.tmp'); tmp.write_text(json.dumps(record, indent=2)+'\n'); tmp.replace(path)
    with (app / '.sci-setup.lock').open('a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        write()
        try:
            build_image('spec2017')
            from scripts.image_identity import image_tag_for
            image = image_tag_for('spec2017', repo)
            script = ('finalize_spec2017_exec.sh' if d.get('phase') == 'inputs'
                      else 'prepare_' + d['workload'] + '_exec.sh')
            cmd = ['docker','run','--rm','--name',d['experiment']+'_'+getpass.getuser(),
                   '--user',f'{os.getuid()}:{os.getgid()}',
                   '--mount',f'type=bind,source={app},target=/tmp_home/application',
                   '--mount',f'type=bind,source={repo},target=/scarab_infra,readonly=true',
                   '-e','HOME=/tmp','-e','OMP_NUM_THREADS=1','-e','MKL_NUM_THREADS=1',
                   '-e','OPENBLAS_NUM_THREADS=1']
            if d['workload'] in ('spec2017', 'spec2026') and d.get('phase', 'all') in ('all', 'install'):
                cmd += ['--mount',f"type=bind,source={d['source_dir']},target=/setup_source,readonly=true"]
            cmd += [image,'/bin/bash','/scarab_infra/common/scripts/'+script,str(jobs),d.get('phase', 'all')]
            record.update(state='running',image=image,command=cmd); write()
            subprocess.run(cmd, check=True)
            record.update(state='completed',finished_at=now()); write()
        except Exception as exc:
            record.update(state='failed',finished_at=now(),error=str(exc)); write()
            raise
    print(json.dumps(record))
