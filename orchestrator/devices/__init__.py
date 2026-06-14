"""Device controllers — one module per piece of hardware.

Stage 1: the Akai Force (`force`), the Sequential Pro 3 (`pro3`), and the
K-Board Pro 4 listener (`kboard`). Stage 2 adds more (MPC, Pro 2, Prophet-6,
volcas, Pro DJ Link) alongside these per the software-stack layout.
"""

from .dj import CdjController, DjmController, DjsController
from .force import ForceController
from .kboard import KBoardListener, describe_chord, note_name
from .mpc import MpcController
from .pro2 import Pro2Controller
from .pro3 import Pro3Controller
from .prodj import ProDjListener
from .prophet6 import Prophet6Controller
from .squid import SquidController
from .volca import VolcaController

__all__ = [
    "CdjController",
    "DjmController",
    "DjsController",
    "ForceController",
    "MpcController",
    "Pro2Controller",
    "Pro3Controller",
    "Prophet6Controller",
    "ProDjListener",
    "SquidController",
    "VolcaController",
    "KBoardListener",
    "describe_chord",
    "note_name",
]
