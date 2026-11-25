"""Export native SCI definitions from SPEC2026's official reference commands."""
import hashlib
import json
from pathlib import Path
import shlex
import sys


def command_args(line, suffix):
    tokens = shlex.split(line)
    matches = [i for i,t in enumerate(tokens) if Path(t).name.endswith(suffix)]
    if not matches:
        return None
    if len(matches) != 1:
        raise ValueError('Ambiguous benchmark executable')
    tokens = tokens[matches[0]:]
    args = []
    i = 0
    while i < len(tokens):
        token = tokens[i]
        if token in ('>', '>>', '1>', '1>>', '2>', '2>>'):
            if i + 1 == len(tokens):
                raise ValueError('Missing redirect target')
            i += 2
            continue
        if token in ('|', '||', '&&', ';', '&'):
            raise ValueError('Unsupported compound SPEC command')
        args.append(token)
        i += 1
    return args


def export(root):
    profile = 'exec-m64'
    cpu = root / 'benchspec/CPU'
    definitions, records, hashes = {}, [], {}
    for suite, subsuite in [('intrate', 'exec_rate_int'), ('fprate', 'exec_rate_fp')]:
        bset = json.loads((cpu / (suite + '.bset')).read_text())
        benchmarks = [b for b in bset['benchmarks'] if b not in bset['no_output']]
        workloads = definitions[subsuite] = {}
        for benchmark in benchmarks:
            run = cpu / benchmark / 'run' / ('run_base_refrate_' + profile + '.0000')
            source = run / 'speccmds.cmd'
            count = 0
            for line in source.read_text().splitlines():
                if not line.startswith(('-o ', '-i ', '-e ')):
                    continue
                args = command_args(line, '_base.' + profile)
                if args is None:
                    raise ValueError('Unsupported SPEC command: ' + line)
                count += 1
                binary = run / Path(args[0]).name
                with binary.open('rb') as f:
                    if f.read(4) != b'\x7fELF':
                        raise ValueError('Not an ELF: ' + str(binary))
                if binary not in hashes:
                    digest = hashlib.sha256()
                    with binary.open('rb') as f:
                        for chunk in iter(lambda: f.read(1024*1024), b''):
                            digest.update(chunk)
                    hashes[binary] = digest.hexdigest()
                args[0] = str(binary)
                # First token must stay unquoted: SCI uses it to find the run dir.
                cmd = args[0] + ' ' + ' '.join(t if t == '<' else shlex.quote(t) for t in args[1:])
                cmd = cmd.rstrip().replace('/tmp_home/application', r'\$tmpdir/application')
                workload = benchmark.split('.', 1)[1] + ('' if count == 1 else '_' + str(count))
                workloads[workload] = {
                    'simulation': {'prioritized_mode':'exec', 'exec':{
                        'image_name':'spec2017', 'segment_size':10000000,
                        'env_vars':'SCARAB_EXEC_UNLIMITED_STACK=1 SCARAB_COPY_LOCAL_RUNDIR=1 OMP_NUM_THREADS=1 OPENBLAS_NUM_THREADS=1 MKL_NUM_THREADS=1 PYTHONHASHSEED=0',
                        'binary_cmd':cmd, 'client_bincmd':None}},
                    'native_provenance': {'profile':'exec_v001', 'spec_version':'1.0.1',
                        'benchmark':benchmark, 'command_index':count,
                        'simpoints':'not_generated', 'sampling':'program_start_only'}}
                records.append({'subsuite':subsuite,'workload':workload,
                                'binary':str(binary),'binary_sha256':hashes[binary],
                                'speccmds_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),
                                'official_args':args})
            if not count:
                raise ValueError('No commands: ' + str(source))
    (root / 'scarab-workloads.json').write_text(json.dumps({'spec2026':definitions}, indent=2)+'\n')
    (root / 'scarab-command-manifest.json').write_text(json.dumps(records, indent=2)+'\n')
    print(json.dumps({k:len(v) for k,v in definitions.items()}))


if __name__ == '__main__':
    export(Path(sys.argv[1]))
