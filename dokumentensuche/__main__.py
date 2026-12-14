# SPDX-License-Identifier: AGPL-3.0-or-later
# SPDX-FileCopyrightText: 2026 Energiefabrik Dresden GmbH
"""python -m dokumentensuche"""
import sys

from dokumentensuche.cli import main

if __name__ == "__main__":  # pragma: no cover - Einstieg, getestet über cli.main
    sys.exit(main())
