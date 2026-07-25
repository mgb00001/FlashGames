"""The GTK4 / libadwaita layer.

Deliberately thin. Every page renders a value object the headless layers already
produce — ``SystemReport``, ``DiscReport``, ``GameRecord`` — and every action it
offers is a call into ``probe``, ``provision``, ``prefix``, ``library`` or
``imaging``. There is no logic here that the CLI does not also have, which is what
plan section 11's "build the CLI path first" sequencing buys.

Importing this package pulls in ``gi``, so nothing outside ``ui`` and ``app`` may
import it — the CLI must keep working on a machine with no GTK at all.
"""
