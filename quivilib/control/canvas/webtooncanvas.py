import wx

from quivilib.control.cache import ImageCacheLoaded
from quivilib.control.canvas.canvas import CanvasController
from quivilib.interface.canvasadapter import CanvasLike
from quivilib.model import Settings
from quivilib.model.canvas.canvas import PaintedRegion
from quivilib.model.canvas.webtooncanvas import WebtoonCanvas


class DualPageCanvasController(CanvasController):
    """A canvas that displays multiple images at once, stacked on top of each other. This is to emulate a browser/smartphone's display
    of a webtoon (or "infinite scroll" mode for any comic)
    """

    def __init__(self, view: CanvasLike, settings: Settings, oldcontroller: CanvasController | None = None):
        #PEP 823. Using 'and' gives wrong type hint.
        oldcanvas = None
        if oldcontroller is not None:
            oldcanvas = oldcontroller.canvas
        canvas = WebtoonCanvas('canvas', settings, oldcanvas)
        super().__init__(view, canvas, settings, oldcontroller)

    def on_canvas_painted(self, *, dc: wx.DC, painted_region: PaintedRegion):
        pass

    def close_img(self):
        #webtoon/dual only
        pass

    def on_request_open_image(self, *, container, item, preload=False):
        #Do something
        pass

    def on_cache_image_loaded(self, *, request: ImageCacheLoaded):
        # Do something
        pass

    #Zoom functions - leave alone. But needs to be updated in the canvas.
    #Webtoon in particular needs to ignore "height" when auto-resizing, regardless of settings
