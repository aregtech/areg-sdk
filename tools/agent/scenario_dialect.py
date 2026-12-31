# Copyright (c) Aregtech
#
# The wording run_scenarios.py prints when the project is an areg one. The runner
# itself names no framework; every remedy that names a file or a command of this
# one is here. A project built with another framework carries its own file of this
# name, and neither ever sees the other's words.
#
# "{tools}" in a value is the directory run_scenarios.py was started from.

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from interpreter import PYTHON  # noqa: E402

# The sources a stale binary is compared against, beyond .cpp/.hpp/.h/.cc/.cxx.
SOURCE_SUFFIXES = ('.siml', '.fsml', '.dtml')

# The files that describe the project and whose edits outdate a build.
SPEC_FILES = ('bodies.txt', 'fix.txt', 'design.json')

# A stop whose trigger is still an open section.
FILL_HOLE = ('Fill it in fix.txt with one line the lead prints while '
             '{proc} serves it')

# A lead that finishes before the stop can match.
HOLD_THE_LEAD = ('hold it there with a {"name": "...", "wait": <ms>} step in '
                 'design.json, right after the step whose output the stop matches')
HOLD_THE_LEAD_LATE = ('add a {"name": "...", "wait": 1000} step in design.json '
                      'right after the step whose output the stop matches')

# A stop on a step the lead never began.
STEP_SKIPPED = ('a go_to jumped past it, or the steps ended before it. A go_to from a step '
                'before it lands on it or before it; a branch of your own goes after it')

# A router port served by a process that is not the project's own router.
FOREIGN_ROUTER = ('a router from another areg build is not supported and the mismatch '
                  'is not detected: stop it, or give this project another router port '
                  'in its areg.init')

# Building.
BUILD_COMMAND = PYTHON.replace('{', '{{').replace('}', '}}') + ' {tools}/build_project.py'
BUILD_AND_RUN = 'Build and run in one call with build_project.py --spec <design> --run.'
NOTHING_TO_REBUILD = ('build_project.py --run would rebuild nothing and run the '
                      'same scenarios.')

# Markers left open.
FILL_MARKERS = ('Send its section as fix.txt with build_project.py --write fix.txt, '
                'which fills it in the same call, or write it in place and delete the line.\ncheck_contract.py reports the same markers as P-17.')
