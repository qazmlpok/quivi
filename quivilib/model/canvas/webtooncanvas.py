from quivilib.interface.imagehandler import ImageHandler
from quivilib.model.canvas.canvas import BaseCanvas
from quivilib.model.commandenum import FitSettings


class WebtoonCanvas(BaseCanvas):
    """A canvas that displays all images (at the same width) at once, on top of each other. Intended for the display of Webtoons
    If a 90 or 270 degree rotation is used, this needs to instead display everything side by side.
    The point is that everything is displayed as if it were a single, concatenated image.
    """
    def __init__(self, name: str, settings, oldobj: BaseCanvas|None = None):
        super().__init__(name, settings, oldobj)

    def is_grouped(self):
        return True

    @property
    def width(self):
        if not self.img:
            return 0
        #This will need to be the max of all the images in the entire container. Which is a problem because they won't all be loaded.
        return super().width
    @property
    def height(self):
        if not self.img:
            return 0
        #This will need to sum all the images in the entire container. Which is a problem because they won't all be loaded.
        return super().height

    def rotate(self, clockwise: int):
        print("Rotate not allowed for now.")
        pass

    def img_is_active(self, img: ImageHandler):
        # Return true if img is any of the currently displayed images
        return img == self.img

    def close_img(self):
        super().close_img()
        #Close all open images

    def set_zoom_by_fit_type(self, fit_type: FitSettings.FitType, scr_w = -1):
        if not self.img:
            return
        #Webtoon canvas must disallow height when considering auto-zoom
        fit_type: FitSettings.FitType = (fit_type & (~FitSettings.FitType.HEIGHT))
        super().set_zoom_by_fit_type(fit_type, scr_w)

