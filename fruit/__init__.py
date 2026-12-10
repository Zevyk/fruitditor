"""fruit : bibliothèque de référence pour le format de fichier .fruit."""

from .codec import *  # noqa: F401,F403
from .codec import __all__ as _codec_all
from .errors import *  # noqa: F401,F403
from .errors import __all__ as _errors_all

__version__ = "1.0.0"
__all__ = list(_codec_all) + list(_errors_all)
