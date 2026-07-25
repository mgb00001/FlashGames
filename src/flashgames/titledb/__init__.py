"""The per-title compatibility database.

Per-title quirks live in ``data/titles.json``, never in a ``.py`` file (plan design
principle 5), so the database can be updated independently of the app.
"""

from __future__ import annotations

from flashgames.titledb.loader import Title, TitleDatabase, load_bundled

__all__ = ["Title", "TitleDatabase", "load_bundled"]
