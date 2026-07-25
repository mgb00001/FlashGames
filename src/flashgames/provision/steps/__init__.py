"""One module per kind of privileged work, plus the registry the helper dispatches on.

Each handler takes the :class:`~flashgames.provision.steps.base.Context` and the
step, and either returns (success, possibly skipped) or raises
:class:`~flashgames.provision.steps.base.StepFailed` with a plain-English hint.
"""

from __future__ import annotations

from flashgames.provision.actions import Action
from flashgames.provision.steps.apt import (
    add_wine_sources,
    apt_install,
    apt_update,
    install_wine_key,
)
from flashgames.provision.steps.base import Context, Handler, StepFailed, StepOutcome
from flashgames.provision.steps.system import add_i386, add_user_to_group
from flashgames.provision.steps.verify import verify

__all__ = [
    "HANDLERS",
    "Context",
    "Handler",
    "StepFailed",
    "StepOutcome",
]

#: Action -> handler. The helper refuses any action absent from this mapping, so
#: this dict and :class:`Action` are the complete list of what root will do.
HANDLERS: dict[Action, Handler] = {
    Action.ADD_I386: add_i386,
    Action.INSTALL_WINE_KEY: install_wine_key,
    Action.ADD_WINE_SOURCES: add_wine_sources,
    Action.APT_UPDATE: apt_update,
    Action.APT_INSTALL: apt_install,
    Action.ADD_USER_TO_GROUP: add_user_to_group,
    Action.VERIFY: verify,
}
