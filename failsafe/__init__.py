# SPDX-License-Identifier: GPL-3.0-or-later
"""Failsafe — a read-only Blender extension that catches physics and
simulation-cache problems before you render.

36 checks in three groups (Physics Setup, Simulation Caches, Render Readiness). The cache checks
verify the actual files on disk instead of trusting Blender's "baked" flags,
which stay True after the cache files are gone.
"""
from . import operators
from . import handlers
from . import ui

# Importing the check modules registers every check into engine.CHECKS via the
# @check decorator. Keep these imports — removing them hides the checks.
from . import checks_setup  # noqa: F401
from . import checks_cache   # noqa: F401
from . import checks_render  # noqa: F401


def register():
    operators.register()
    handlers.register()
    ui.register()


def unregister():
    ui.unregister()
    handlers.unregister()
    operators.unregister()
