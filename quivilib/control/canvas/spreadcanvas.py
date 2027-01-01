from quivilib.control.canvas.canvas import CanvasController
from quivilib.interface.canvasadapter import CanvasLike
from quivilib.model import Settings
from quivilib.model.canvas.spreadcanvas import SpreadPageCanvas


class SpreadCanvasController(CanvasController):
    """A canvas that displays a single image at once, but treats wide images as if they're half the width for the purpose of the initial zoom.
    The purpose of this is to have consistent zoom levels when reading a manga that has some pages joined together as spreads."""

    def __init__(self, name: str, view: CanvasLike, settings: Settings, oldcontroller: CanvasController | None = None):
        #PEP 823. Using 'and' gives wrong type hint.
        oldcanvas = None
        if oldcontroller is not None:
            oldcanvas = oldcontroller.canvas
        canvas = SpreadPageCanvas('canvas', settings, oldcanvas)
        super().__init__(view, settings, canvas=canvas, oldcontroller=oldcontroller)

    #I think this only needs the default zoom function change.
    #It's kinda so trivial I can't be bothered to do anything right now