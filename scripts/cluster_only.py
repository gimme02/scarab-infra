"""Standalone execution-driven BBV clustering, registration, and progress.

No memtrace is created. Each successful workload is registered atomically; the
run manifest keeps failed/pending inputs visible and guards subsequent sweeps.
"""
import copy
import fcntl
import hashlib
import json
import math
import os
from pathlib import Path
import re
import subprocess
import tempfile
import threading
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone


def now():
    return datetime.now(timezone.utc).isoformat()


def atomic_json(path, data):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=path.name + '.', dir=path.parent)
    try:
        with os.fdopen(fd, 'w') as f:
            json.dump(data, f, indent=2, separators=(',', ':'))
            f.write('\n')
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.unlink(tmp)


def identity(config):
    return '/'.join(config[x] for x in ('suite', 'subsuite', 'workload'))


def digest(data):
    return hashlib.sha256(json.dumps(data, sort_keys=True).encode()).hexdigest()


def flow_dir(desc):
    return Path(desc['root_dir']) / 'simpoint_flow' / desc['trace_name']


def validate(desc):
    configs = desc['trace_configurations']
    if not configs or any(c['trace_type'] != 'cluster_only' for c in configs):
        raise ValueError('Standalone cluster_only cannot be mixed with trace modes')
    if desc['workload_manager'] != 'manual':
        raise ValueError('Standalone cluster_only registration currently requires manual runner')
    limit = desc.get('max_concurrent_workloads', 4)
    if type(limit) is not int or limit < 1:
        raise ValueError('max_concurrent_workloads must be a positive integer')
    seen = set()
    for c in configs:
        for field in ('suite', 'subsuite', 'workload'):
            if not re.fullmatch(r'[A-Za-z0-9_.-]+', c[field]) or c[field] in ('.', '..'):
                raise ValueError('Unsafe/missing ' + field)
        # Legacy trace paths and container names are keyed by workload alone.
        run_name = c.get('run_name', c['workload'])
        if not re.fullmatch(r'[A-Za-z0-9_.-]+', run_name) or run_name in ('.', '..'):
            raise ValueError('Invalid run_name')
        if run_name in seen:
            raise ValueError('cluster_only workload names must be unique within a descriptor')
        seen.add(run_name)
        for field in ('segment_size', 'clustering_k'):
            if type(c.get(field)) is not int or c[field] < 1:
                raise ValueError(field + ' must be a positive integer')
        if type(c.get('warmup', 0)) is not int or c.get('warmup', 0) < 0:
            raise ValueError('warmup must be nonnegative')
        if any(x.startswith(('SCARAB_SIMPOINT_SEGMENT_SIZE=', 'SCARAB_CLUSTER_ONLY_EXEC='))
               for x in (c.get('env_vars') or '').split()):
            raise ValueError('Segment size and mode must be configured through descriptor fields')


def pairs(path, value_type):
    result = {}
    for line in Path(path).read_text().splitlines():
        if not line.strip():
            continue
        value, label = line.split()
        label = int(label)
        if label < 0 or label in result:
            raise ValueError('Invalid or duplicate cluster label: ' + str(path))
        result[label] = value_type(value)
    if not result:
        raise ValueError('Empty SimPoint file: ' + str(path))
    return result


def registration_entry(config, directory):
    directory = Path(directory)
    meta = json.loads((directory / 'cluster_only_complete.json').read_text())
    size = int((directory / 'fingerprint/segment_size').read_text())
    if size != config['segment_size'] or meta['segment_size'] != size:
        raise ValueError('Fingerprint segment size differs from descriptor')
    if meta['max_k'] != config['clustering_k']:
        raise ValueError('Clustering maxK differs from descriptor')
    regions = pairs(directory / 'simpoints/opt.p.lpt0.99', int)
    weights = pairs(directory / 'simpoints/opt.w.lpt0.99', float)
    if regions.keys() != weights.keys() or len(regions) > config['clustering_k']:
        raise ValueError('Mismatched SimPoint labels or excessive cluster count')
    if len(set(regions.values())) != len(regions) or any(r < 0 or r >= meta['bbv_segments'] for r in regions.values()):
        raise ValueError('Invalid/duplicate SimPoint region index')
    if any(not math.isfinite(w) or w <= 0 for w in weights.values()):
        raise ValueError('Invalid SimPoint weight')
    total = sum(weights.values())
    if not 0.98 <= total <= 1.0001:
        raise ValueError('Unexpected SimPoint weight coverage: ' + str(total))
    executable = {k: config.get(k) for k in ('image_name', 'env_vars', 'binary_cmd', 'client_bincmd')}
    executable['segment_size'] = size
    # Existing SCI convention: cluster_id is the zero-based instruction region;
    # segment_id is SimPoint's cluster label. exec computes start=cluster_id*size.
    return {
        'simulation': {'prioritized_mode': 'exec', 'exec': executable},
        'simpoints': [{'cluster_id': regions[k], 'segment_id': k, 'weight': weights[k]} for k in sorted(regions)],
        'clustering': {
            'type': 'cluster_only', 'source_dir': str(directory),
            'segment_size': size, 'max_k': config['clustering_k'],
            'warmup': config.get('warmup', 0), 'weight_sum': total,
            'source_workload': config.get('source_workload'),
            'config_sha256': digest(config), 'fingerprint': meta,
            'simpoint_files_sha256': {name: hashlib.sha256((directory / 'simpoints' / name).read_bytes()).hexdigest()
                                     for name in ('opt.p.lpt0.99', 'opt.w.lpt0.99')},
        },
    }


def register(config, directory, db_path):
    entry = registration_entry(config, directory)  # Validate before any DB write.
    db_path = Path(db_path)
    with open(str(db_path) + '.cluster_only.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        db = json.loads(db_path.read_text())
        group = db.setdefault(config['suite'], {}).setdefault(config['subsuite'], {})
        old = group.get(config['workload'], {})
        if old.get('simpoints') and old.get('clustering', {}).get('config_sha256') != digest(config):
            raise ValueError('Refusing to replace existing SimPoints; choose a new subsuite')
        merged = copy.deepcopy(old)
        simulation = merged.setdefault('simulation', {})
        simulation.update(entry.pop('simulation'))  # Preserve other available modes.
        merged.update(entry)
        group[config['workload']] = merged
        atomic_json(db_path, db)
        # Match existing SCI top-SimPoint DB behavior without mutating full weights.
        from workloads import extract_top_simpoints
        top = copy.deepcopy(db)
        extract_top_simpoints.modify_simpoints_in_place(top)
        atomic_json(db_path.with_name('workloads_top_simp.json'), top)
    return merged


def mark_stopped(desc):
    """Reconcile an acknowledged SCI stop; never erase completed registrations."""
    directory = flow_dir(desc)
    path = directory / 'cluster_only_status.json'
    if not path.exists():
        return
    with open(directory / '.cluster_only.lock', 'a') as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        state = json.loads(path.read_text())
        if state['state'] in ('completed', 'failed', 'stopped'):
            return
        stamp = now()
        for row in state['workloads'].values():
            if row['state'] == 'running':
                row.update(state='interrupted', stopped_at=stamp)
        state.update(state='stopped', stopped_at=stamp)
        atomic_json(path, state)


def print_status(desc):
    path = flow_dir(desc) / 'cluster_only_status.json'
    if not path.exists():
        print(json.dumps({'state': 'not_started', 'total': len(desc['trace_configurations'])}))
        return
    status = json.loads(path.read_text())
    counts = {}
    for row in status['workloads'].values():
        counts[row['state']] = counts.get(row['state'], 0) + 1
    print(json.dumps({'state': status['state'], 'total': len(status['workloads']),
                      'counts': counts, 'manifest': str(path),
                      'active': [k for k, v in status['workloads'].items() if v['state'] == 'running'],
                      'failed': {k: v.get('error') for k, v in status['workloads'].items() if v['state'] == 'failed'}}, indent=2))


def require_complete(sim_desc, db):
    for path in sim_desc.get('requires_cluster_only', []):
        state = json.loads(Path(path).read_text())
        if state['state'] != 'completed' or any(x['state'] != 'registered' for x in state['workloads'].values()):
            raise ValueError('SimPoint set incomplete: ' + path)
        for key, row in state['workloads'].items():
            suite, subsuite, workload = key.split('/')
            entry = db.get(suite, {}).get(subsuite, {}).get(workload, {})
            if not entry.get('simpoints') or entry.get('clustering', {}).get('config_sha256') != row['config_sha256']:
                raise ValueError('Registered SimPoints missing/changed: ' + key)


def run(user, desc, db_path, infra_dir, dbg_lvl=2):
    from .utilities import write_trace_docker_command_to_file
    from .utilities import prepare_docker_image
    from .image_identity import image_tag_for
    validate(desc)
    directory = flow_dir(desc)
    directory.mkdir(parents=True, exist_ok=True)
    # Exclude a concurrent launch of the same descriptor across the entire run.
    with open(directory / '.cluster_only.lock', 'a') as run_lock:
        fcntl.flock(run_lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        status_path = directory / 'cluster_only_status.json'
        if status_path.exists():
            raise ValueError('Existing cluster-only run; use a versioned descriptor')
        state = {'state': 'preparing', 'started_at': now(), 'descriptor_sha256': digest(desc),
                 'workloads': {identity(c): {'state': 'pending', 'config_sha256': digest(c)} for c in desc['trace_configurations']}}
        atomic_json(status_path, state)
        # Image preparation is serial. Pure BBV generation does not need a Scarab build.
        try:
            for image in dict.fromkeys(c['image_name'] for c in desc['trace_configurations']):
                prepare_docker_image(image, image_tag_for(image, infra_dir), dbg_lvl)
        except (Exception, SystemExit) as exc:
            state.update(state='failed', error=str(exc), finished_at=now())
            atomic_json(status_path, state)
            raise
        state['state'] = 'running'
        mutex = threading.Lock()
        def update(key, **values):
            with mutex:
                state['workloads'][key].update(values)
                atomic_json(status_path, state)
        def job(c):
            key = identity(c)
            run_name = c.get('run_name', c['workload'])
            home = directory / run_name
            home.mkdir(exist_ok=True)
            script = home / 'run_cluster_only.sh'
            env = (c.get('env_vars') or '').split() + [
                'SCARAB_SIMPOINT_SEGMENT_SIZE=' + str(c['segment_size']), 'SCARAB_CLUSTER_ONLY_EXEC=1']
            container = f"{c['image_name']}_{run_name}_{desc['trace_name']}_cluster_only_{user}"
            try:
                update(key, state='running', started_at=now(), log=str(home / 'log.out'))
                write_trace_docker_command_to_file(user, os.getuid(), os.getgid(), container,
                    run_name, c['image_name'], desc['trace_name'], desc['traces_dir'], desc['root_dir'],
                    env, c['binary_cmd'], c.get('client_bincmd'), 'cluster_only', c.get('dynamorio_args'),
                    c['clustering_k'], str(script), infra_dir, desc['application_dir'])
                with open(home / 'log.out', 'w') as out, open(home / 'log.err', 'w') as err:
                    result = subprocess.run(['/bin/bash', str(script)], stdout=out, stderr=err)
                if result.returncode:
                    raise RuntimeError('cluster process exited ' + str(result.returncode))
                entry = register(c, home, db_path)
                update(key, state='registered', finished_at=now(), simpoints=len(entry['simpoints']), weight_sum=entry['clustering']['weight_sum'])
            except (Exception, SystemExit) as exc:
                update(key, state='failed', finished_at=now(), error=str(exc))
        with ThreadPoolExecutor(max_workers=desc.get('max_concurrent_workloads', 4)) as pool:
            list(pool.map(job, desc['trace_configurations']))
        failed = any(x['state'] != 'registered' for x in state['workloads'].values())
        state.update(state='failed' if failed else 'completed', finished_at=now())
        atomic_json(status_path, state)
        if failed:
            raise RuntimeError('Some cluster-only inputs failed; see ' + str(status_path))
