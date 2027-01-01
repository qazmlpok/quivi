from quivilib.control.canvas.canvas import CanvasController
from quivilib.interface.canvasadapter import CanvasLike
from quivilib.model import Settings
from quivilib.model.canvas.canvas import Canvas


class SinglePageCanvasController(CanvasController):
    """A canvas that displays a single page. This is the default, most basic view
    """

    def __init__(self, view: CanvasLike, settings: Settings, oldcontroller: CanvasController | None = None):
        #PEP 823. Using 'and' gives wrong type hint.
        oldcanvas = None
        if oldcontroller is not None:
            oldcanvas = oldcontroller.canvas
        canvas = Canvas(view, settings, oldcanvas)
        super().__init__(view, settings, canvas=canvas, oldcontroller=oldcontroller)
