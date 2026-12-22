"""One execution deadline and evidence identity per hosted job."""
import json
import math
import os
import time


def now():
    # CLOCK_MONOTONIC is shared across processes on both CI hosts and macOS.
    # Python 3.9 on macOS reports a process-local offset for time.monotonic().
    return time.clock_gettime(time.CLOCK_MONOTONIC)


def identity():
    return {
        'source_sha': os.getenv('SOURCE_SHA'), 'tested_sha': os.getenv('TESTED_SHA'),
        'run_id': os.getenv('GITHUB_RUN_ID'), 'run_attempt': os.getenv('GITHUB_RUN_ATTEMPT'),
        'job': os.getenv('GITHUB_JOB'), 'shard': os.getenv('CI_SHARD_ID'),
    }


def hosted_context(directory):
    """Reject a missing, replaced, or stale deadline before running or certifying a stage."""
    deadline = float(os.environ['CI_EXECUTION_DEADLINE'])
    context = dict(identity(), monotonic_deadline=deadline)
    budget = json.loads((directory / 'job-budget.json').read_text())
    if (not math.isfinite(deadline) or not all(context.values()) or not isinstance(budget, dict)
            or any(budget.get(k) != v for k, v in context.items())):
        raise ValueError('Missing or mismatched execution budget or job identity')
    return context
