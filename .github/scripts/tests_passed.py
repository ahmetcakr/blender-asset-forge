"""Decide the 'Tests passed' check from the run's jobs (the GitHub API's /jobs list, as JSON).

It passes when the change detection succeeded and every test job passed. One exception: a macOS
job that GitHub never started (no runner took it, no step ran) is let through with a warning.
macOS runners are often short of capacity, and GitHub then cancels the job before it runs; that
says nothing about the code. A macOS job that ran and failed, or any other job that did not pass,
still fails the check.

    python tests_passed.py jobs.json
Environment: CHANGES and TESTS, the results of the 'changes' and 'test' jobs.
"""

import json
import os
import sys

OWN = ('What changed', 'Tests passed')


def never_started(job):
    return (job.get('conclusion') == 'cancelled' and not job.get('runner_name')
            and not job.get('steps'))


def verdict(changes, tests, jobs):
    """(ok, lines to print)."""
    if changes != 'success':
        return False, [f'::error::the change detection did not succeed ({changes})']
    if tests in ('success', 'skipped'):
        return True, [f'tests: {tests}']
    ok, lines = True, []
    for job in jobs:
        name = job.get('name', '')
        if name in OWN:
            continue
        if job.get('conclusion') == 'success':
            lines.append(f'passed: {name}')
        elif name.startswith('macos') and never_started(job):
            lines.append(f'::warning::{name}: GitHub found no macOS runner for it and cancelled it '
                         'before any step ran; not counted. Re-run it when macOS runners are free.')
        else:
            ok = False
            lines.append(f'::error::{name}: {job.get("conclusion") or job.get("status")}')
    return ok, lines


def main():
    with open(sys.argv[1], encoding='utf-8') as fh:
        data = json.load(fh)
    jobs = data['jobs'] if isinstance(data, dict) else data
    ok, lines = verdict(os.environ.get('CHANGES', ''), os.environ.get('TESTS', ''), jobs)
    print('\n'.join(lines))
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
