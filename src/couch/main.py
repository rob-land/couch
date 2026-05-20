"""Application entry point.

Run with ``--debug`` to enable verbose logging.
"""

from __future__ import annotations

import sys

from .logging_setup import configure_logging
from .application import CouchApplication


def main(argv=None):
    configure_logging()
    return CouchApplication().run(argv if argv is not None else sys.argv)


if __name__ == "__main__":
    sys.exit(main())
