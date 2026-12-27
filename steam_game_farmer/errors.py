# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com>

"""Expected, user-facing exceptions."""


class IdleMasterError(RuntimeError):
    """Base class for errors that should be reported without a traceback."""


class ConfigError(IdleMasterError, ValueError):
    """The configuration file or command line options are invalid."""


class SteamLoginError(IdleMasterError):
    """Steam refused the login or the connection could not be established."""


class CookieError(SteamLoginError):
    """The supplied Steam Community cookies are invalid or expired."""


class BadgeSourceError(IdleMasterError):
    """The Steam Community badge pages could not be read."""
