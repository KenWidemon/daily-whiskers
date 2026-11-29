"""Require explicit job success AND all same-attempt evidence."""
import json
import os
from pathlib import Path
import sys

from ui_shards import aggregate, require


def verify(needs, directory):
    expected = {'build-and-test', 'ui-shards'}
    require(set(needs) == expected, 'Missing or unexpected producer job')
    require(all(needs[job].get('result') == 'success' for job in expected),
            'Producer job failed, timed out, was skipped, or was cancelled')
    return aggregate(directory)


if __name__ == '__main__':
    try:
        verify(json.loads(os.environ['NEEDS_JSON']), Path('build/evidence'))
    except (ValueError, OSError, KeyError, TypeError) as error:
        sys.exit(f'Rehearsal gate rejected: {error}')
