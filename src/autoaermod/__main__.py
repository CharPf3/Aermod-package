"""Allow running the command as python -m autoaermod."""

import sys

from .cli import main


sys.exit(main())
