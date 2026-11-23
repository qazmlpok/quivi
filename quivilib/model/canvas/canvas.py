from quivilib.interface.canvasadapter import CanvasLike
from quivilib.model.canvas.basecanvas import BaseCanvas


class Canvas(BaseCanvas):
    def __init__(self, view: CanvasLike, settings, oldobj: BaseCanvas|None = None) -> None:
        super().__init__('canvas', view, settings, oldobj)
