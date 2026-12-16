"""``python -m mph_agent`` entry point."""

import os
import sys

from .cli import main

if __name__ == "__main__":
    code = main()
    # A started JVM (MPh/COMSOL) can overwrite the process exit code during
    # interpreter shutdown, which would break the documented 0/1/2 contract
    # (e.g. a failed probe exiting 0).  Flush the streams and exit directly
    # with the code main() returned so the contract holds on every path.
    sys.stdout.flush()
    sys.stderr.flush()
    os._exit(code)