from quivilib.interface.imagehandler import ImageHandler
from quivilib.model.canvas.basecanvas import BaseCanvas


class DualPageCanvas(BaseCanvas):
    """A canvas that displays two images at once, side by side. If an image is calculated as a spread, it will take up the entire canvas.
    The actual display should mimic a real book, meaning the first page is shown by itself
    e.g. [1], [2, 3], [4+5] [6, 7], [8, 9] (with 4+5 being a single combined page). Misaligned spreads will need to make the preceding page display alone
    """
    def __init__(self, name: str, settings, oldobj: BaseCanvas | None = None):
        super().__init__(name, settings, oldobj)
        self.second_img: ImageHandler | None = None

    def paint(self, dc):
        if not self.img:
            return
        if not self.second_img:
            super().paint(dc)
            return
        #TODO: This should take RTL into account. Deal with that later.
        order = [self.img, self.second_img]
        #TODO: Either image could be pushed out of the drawing area and not drawn.
        left = self.left
        order[0].paint(dc, left, self.top)
        left += order[0].width
        order[1].paint(dc, left, self.top)

    def rotate(self, clockwise: int):
        print("Rotate not allowed for now.")
        pass

    #Zoom - problem. Both images need to be zoomed separately.
    #They should be about the same width but this isn't guaranteed.
    #I think reset should make both images go to 100%. Otherwise, zoom separately.

    #These two changes should be enough to deal with left/top scroll restrictions.
    @property
    def width(self):
        if not self.img:
            return 0
        if not self.second_img:
            return super().width
        return self.img.width + self.second_img.width
    @property
    def height(self):
        if not self.img:
            return 0
        if not self.second_img:
            return super().height
        return max(self.img.height, self.second_img.height)

    def is_grouped(self):
        return True

    def effective_width(self):
        """Returns the effective canvas width for displaying image(s).
        If there is one image and it should be displayed full size, returns view_width. Otherwise, returns half.
        """
        full = self.view_width
        if self.img is None:
            return full
        half = full // 2
        #If there is a 2nd image loaded, always use half size.
        if self.second_img is not None:
            return half
        #Spreads take up the whole page.
        if self.is_spread(self.img):
            return full
        #This is for the case of a single image that is displayed by itself, but isn't a spread. i.e. first/last page in the book.
        return half

    def img_is_active(self, img: ImageHandler):
        return super().img_is_active(img) or img == self.second_img

    def close_img(self):
        super().close_img()
        if self.second_img is not None:
            self.second_img.hide()
            self.second_img.close()
            self.second_img = None
            #Send messages too?
