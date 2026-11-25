"""Exact ownership matching for descriptor-specific local SCI launchers."""
import os
import re


def matches_launcher(argv, job_type, job_name, infra_dir):
    if not argv or job_type not in ('simulation', 'trace'):
        return False
    args = list(argv)
    if re.fullmatch(r'python(?:[0-9]+(?:\.[0-9]+)*)?', os.path.basename(args[0])):
        args = args[1:]
    flag = '--sim' if job_type == 'simulation' else '--trace'
    sci = os.path.join(infra_dir, 'sci')
    if len(args) == 3 and args[0] == sci and args[1] == flag:
        return args[2] in (job_name, job_name + '.json')
    module = 'scripts.run_simulation' if job_type == 'simulation' else 'scripts.run_trace'
    if args[:2] != ['-m', module] or any(x in args for x in ('-k', '--kill', '--status')):
        return False
    # Retain legacy module launchers, matching a complete descriptor argument.
    path = os.path.join(infra_dir, 'json', job_name + '.json')
    for i, value in enumerate(args[:-1]):
        if value in ('-d', '--descriptor') and args[i + 1] == path:
            return True
    return False
