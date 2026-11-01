import logging as log
import math
import traceback
from collections.abc import Callable
from functools import partial

from pubsub import pub as Publisher

from quivilib.interface.canvasadapter import CanvasLike
from quivilib.interface.imagehandler import ImageHandler
from quivilib.model.commandenum import FitSettings
from quivilib.util import rescale_by_size_factor

#Number of scrolls at the top/bottom of the image needed to switch to horizontal scroll.
#Maybe a timestamp is more appropriate?
STICKY_LIMIT = 2
class Canvas(object):
    def __init__(self, name: str, settings, oldobj: 'Canvas|None' = None) -> None:
        self.name = name
        if settings:
            self._get_str_setting: Callable[str, int] = partial(settings.get, 'Options')
            self._get_int_setting: Callable[str, int] = partial(settings.getint, 'Options')
            self._get_bool_setting: Callable[str, bool] = partial(settings.getboolean, 'Options')
        if oldobj is None:
            self.img: ImageHandler|None = None
            self._zoom = 1.0
            self._left = 0
            self._top = 0
            self.sticky = 0
        else:
            self.img = oldobj.img
            self._zoom = oldobj._zoom
            self._left = oldobj._left
            self._top = oldobj._top
            self.sticky = oldobj.sticky
        self.view: CanvasLike = None
        self._sendMessage(f'{self.name}.zoom.changed', zoom=self._zoom)
        self.shutdown = False

    def _sendMessage(self, topic, **kwargs):
        Publisher.sendMessage(topic, **kwargs)
        
    def set_view(self, view: CanvasLike):
        """Set the physical canvas view being used.
        
        Model components should not know anything about the view, but
        Canvas has to be a exception. It needs to know the size of the physical
        canvas used to draw the image.
        
        The view isn't passed in the constructor because that would
        require the view to be passed to the model.App object. Instead,
        it is set by the MainController.
        
        @param view: the physical canvas
        @type view: an object with 'width' and 'height' attributes
        """
        self.view = view

    @property
    def view_width(self):
        """Returns the width of the current display area (i.e. depends on the application window size)"""
        return self.view.width

    @property
    def view_height(self):
        """Returns the height of the current display area (i.e. depends on the application window size)"""
        return self.view.height

    def load_img(self, img: ImageHandler, adjust=True) -> None:
        """ Sets an already loaded image (by `image.open`) as the current image for display.
        Due to the cache it is normal that images are opened well before they are actually displayed
        """
        if self.img is not None:
            self.img.hide()
        self.img = img
        self.set_img_callback(img)
        img.start_animation()
        self._zoom = float(img.width) / float(img.base_width)
        self._sendMessage(f'{self.name}.zoom.changed', zoom=self._zoom)
        if adjust:
            self.adjust()
        self._sendMessage(f'{self.name}.image.loaded', img=self.img)
        self._sendMessage(f'{self.name}.changed')

    def set_img_callback(self, img: ImageHandler):
        """Sets the callback on self.img. This is used so that when the underlying image changes
        (due to animation or the cairo delayed resize), the canvas knows to re-draw the image"""
        def load_cb(who: ImageHandler):
            if self.img_is_active(who):
                if self.shutdown:
                    #Try to prevent a race condition with animated images firing the callback in the midst of program shutdown
                    return
                self._sendMessage(f'{self.name}.changed')

        img.set_callback(load_cb)

    def img_is_active(self, img: ImageHandler ):
        return img == self.img

    def close_img(self):
        if self.img:
            self.img.hide()
            self.img.close()
            self.img = None
            self._sendMessage(f'{self.name}.changed')
            self._sendMessage(f'{self.name}.image.loaded', img=None)

    def adjust(self):
        fit_type = self._get_str_setting('FitType')
        fit_type = FitSettings.get_fittype(fit_type)
        self.set_zoom_by_fit_type(fit_type)

    def is_spread(self, img: ImageHandler):
        """ Determine if the given image is a spread - two manga pages joined together as a single image
        Typical manga page aspect ratio is about 1:1.4 (taller than wide). Joining doubles width, giving about 1.4:1 instead.
        """
        if not img:
            return False
        img_w = img.base_width
        img_h = img.base_height
        return img_w > (img_h * 1.3)

    def set_zoom_by_fit_type(self, fit_type: FitSettings.FitType, scr_w = -1):
        if not self.img:
            return
        view_w = self.view_width
        view_h = self.view_height
        spread = self._get_bool_setting('DetectSpreads')
        img_w = self.img.base_width
        img_h = self.img.base_height

        # The setting will be removed so this needs to be tweaked.
        if spread and self.is_spread(self.img):
            #Normal page layout is taller than it is long. If this is not true,
            #assume it's two pages combined. display may be improved by calculating the width based on the "half" pages
            img_w = (img_w+1) // 2

        if (fit_type & FitSettings.FitType.WINDOW) == FitSettings.FitType.WINDOW:
            factor = rescale_by_size_factor(img_w, img_h, view_w, view_h)
        elif (fit_type & FitSettings.FitType.HEIGHT) == FitSettings.FitType.HEIGHT:
            factor = rescale_by_size_factor(img_w, img_h, 0, view_h)
        elif (fit_type & FitSettings.FitType.WIDTH) == FitSettings.FitType.WIDTH:
            factor = rescale_by_size_factor(img_w, img_h, view_w, 0)
        elif (fit_type & FitSettings.FitType.CUSTOM_WIDTH) == FitSettings.FitType.CUSTOM_WIDTH:
            custom_w = self._get_int_setting('FitWidthCustomSize')
            factor = rescale_by_size_factor(img_w, img_h, custom_w, 0)
        elif fit_type == FitSettings.FitType.NONE:
            factor = 1
        else:
            assert False, 'Invalid fit type: ' + str(fit_type)
        if (fit_type & FitSettings.FitType._OVERSIZE):
            factor = 1 if factor > 1 else factor
        self.zoom = factor
        
        self.center()
        Publisher.sendMessage(f'{self.name}.fit.changed', FitType=fit_type)

    def _zoom_image(self, zoom) -> bool:
        """ Shared logic between zoom_to_center (default behavior) and zoom_to_point (new behavior)
        This is still kinda confused because zoom_to_center is used as a setter.
        Returns True if the zoom level changed. Caller needs to handle the left/top adjustment.
        """
        assert self.img is not None
        
        if 0.01 <= zoom <= 16 and not math.isclose(zoom, self._zoom, rel_tol=1e-05):
            original_zoom = self._zoom
            if math.isclose(zoom, 1, rel_tol=1e-03):
                #Done to clear potential floating point inaccuracies. In practice even 1e-07 should be enough.
                zoom = 1
                self._zoom = zoom
            else:
                self._zoom = zoom
            try:
                self.img.resize_by_factor(self._zoom)
            except Exception:
                #Revert without zooming
                log.debug(traceback.format_exc())
                self._zoom = original_zoom
                return False
            return True
        return False
    def zoom_to_point(self, zoom, x:int, y:int) -> None:
        old_w = self.width
        old_h = self.height
        if self._zoom_image(zoom):
            #This isn't perfect, as left and top are properties, and modify the value at times
            #but for the most part it works.
            self.left += int((old_w - self.width) * ((x-self.left) / old_w))
            self.top  += int((old_h - self.height) * ((y-self.top) / old_h))
            self._sendMessage(f'{self.name}.zoom.changed', zoom=self._zoom)

    @property
    def zoom(self) -> float:
        return self._zoom
    @zoom.setter
    def zoom(self, zoom:float) -> None:
        #TODO: (1,3) Refactor: maybe this should be another method;
        #    like this, there are several places in this file where
        #    self._zoom is set and a message must be sent.
        #    So _set_zoom isn't always called when the zoom is set, so
        #    it should be renamed (probably to 'resize')
        old_w = self.width
        old_h = self.height
        if self._zoom_image(zoom):
            self.left += old_w // 2 - self.width // 2
            self.top += old_h // 2 - self.height // 2
            self._sendMessage(f'{self.name}.zoom.changed', zoom=self._zoom)

    @property
    def width(self):
        """Returns the width of the current image (0 if there is no image)"""
        if self.img:
            return self.img.width
        else:
            return 0
    @property
    def height(self):
        """Returns the height of the current image (0 if there is no image)"""
        if self.img:
            return self.img.height
        else:
            return 0

    @property
    def left(self):
        return self._left
    @left.setter
    def left(self, left):
        img_w = self.width
        scr_w = self.view_width
        if scr_w:
            if img_w > scr_w:
                if left > 0:
                    left = 0
                elif left < scr_w - img_w:
                    left = scr_w - img_w
            else:
                if left < 0:
                    left = 0
                elif left > scr_w - img_w:
                    left = scr_w - img_w
        self._left = left

    @property
    def top(self):
        return self._top
    @top.setter
    def top(self, top):
        img_h = self.height
        scr_h = self.view_height
        if scr_h:
            if img_h > scr_h:
                if top > 0:
                    top = 0
                elif top < scr_h - img_h:
                    top = scr_h - img_h
            else:
                if top < 0:
                    top = 0
                elif top > scr_h - img_h:
                    top = scr_h - img_h
        self._top = top

    def scroll_hori(self, amount, reverse_direction = False):
        """ Scrolls the canvas. Just calls _set_left.
        """
        if reverse_direction:
            amount = -amount
        self.left += amount
    
    def scroll_vert(self, amount, reverse_direction = False):
        """ Scrolls the canvas. Calls _set_top.
        However if the image is wider than the viewport and the canvas is already scrolled
        to the top (or bottom, depending on direction), it will instead scroll left/right.
        """
        if reverse_direction:
            amount = -amount
        old_top = self.top
        self.top += amount
        #If the scroll didn't move at all, scroll to the left/right instead (if possible)
        #To avoid accidental left/right scrolling, a counter is used to "delay" the scroll.
        side_scroll = self._get_bool_setting('HorizontalScrollAtBottom')
        if (side_scroll and old_top == self.top and self.width > self.view_width):
            self.sticky += 1
            if self.sticky > STICKY_LIMIT:
                rtl = self._get_bool_setting('UseRightToLeft')
                self.scroll_hori(amount, rtl)
        else:
            self.sticky = 0
        
    def center(self):
        #TODO: Should rename. This only centers if the img is smaller than the viewport
        scr_w = self.view_width
        scr_h = self.view_height
        img_w = self.width
        img_h = self.height
        if img_w > scr_w:
            rtl = self._get_bool_setting('UseRightToLeft')
            #align left (TODO: (1,4) Improve: customizable?
            if rtl:
                #Scroll all the way to the right
                self.left = scr_w - img_w
            else:
                self.left = 0
        else:
            #center
            self.left = scr_w // 2 - img_w // 2
        if img_h > scr_h:
            #align top
            self.top = 0
        else:
            #center
            self.top = scr_h // 2 - img_h // 2
        self.sticky = 0
    
    @property
    def y_centered(self):
        scr_h = self.view_height
        img_h = self.height
        return (self.top == scr_h // 2 - img_h // 2)
    @property
    def x_centered(self):
        scr_w = self.view_width
        img_w = self.width
        return (self.left == scr_w // 2 - img_w // 2)
    @property
    def centered(self):
        return self.x_centered and self.y_centered
    
    def copy_to_clipboard(self):
        if self.img is not None:
            self.img.copy_to_clipboard()

    def has_image(self):
        return self.img is not None

    def paint(self, dc):
        if not self.img:
            return
        self.img.paint(dc, self.left, self.top)
    
    def rotate(self, clockwise: int):
        if not self.img:
            return

        self.img.rotate(clockwise)

        if self.img.width < self.view_width and self.img.height < self.view_height:
            #If zoomed out, rotate around the image center
            x_offset = self.left + (self.height - self.width) // 2
            y_offset = self.top + (self.width - self.height) // 2
            self.left = x_offset
            self.top = y_offset
        else:
            #If zoomed in, rotate around the canvas center
            #Rotating clockwise will move a point from `(x, y)` to `(img.width - y, x)`
            #The below calculations basically get the center from (left, top), rotate that, and convert back to left and top.

            half_view = (self.view_width // 2, self.view_height // 2)
            if clockwise == 1:
                calc_left = -self.img.width - self.top + half_view[0] + half_view[1]
                calc_top = self.left - half_view[0] + half_view[1]
            else:
                calc_left = self.top + half_view[0] - half_view[1]
                calc_top = -self.img.height - self.left + half_view[0] + half_view[1]

            # Override setter. This can push the image out of bounds. This is acceptable (desired) here.
            self._left = calc_left
            self._top = calc_top

        self._sendMessage(f'{self.name}.changed')

    def is_grouped(self):
        """Return true if this canvas is supposed to group images when selecting next/prev (i.e. "is this DualPageCanvas?") """
        return False

    def shutdown_received(self):
        self.shutdown = True

    def scuttle(self):
        #Set these to None so any attempt to use the old object triggers a bunch of errors.
        proplist = ['name', 'img', 'view', '_zoom', '_left', '_top', '_sendMessage', 'paint', 'shutdown_received', 'load_img', 'close_img']
        for n in proplist:
            setattr(self, n, None)

class SinglePageCanvas(Canvas):
    """A standard canvas, for the default Quivi behavior. Displays a single image that can be zoomed/panned freely."""
    def __init__(self, name: str, settings, oldobj: Canvas|None = None):
        super().__init__(name, settings, oldobj)

class SpreadPageCanvas(Canvas):
    """A canvas that displays one image at a time. If the image appears to be two pages joined horizontally,
    it will be zoomed as if the width was half the actual size, making it display the same size as other pages.
    """
    def __init__(self, name: str, settings, oldobj = None):
        super().__init__(name, settings, oldobj)


class DualPageCanvas(Canvas):
    """A canvas that displays two images at once, side by side. If an image is calculated as a spread, it will take up the entire canvas.
    The actual display should mimic a real book, meaning the first page is shown by itself
    e.g. [1], [2, 3], [4+5] [6, 7], [8, 9] (with 4+5 being a single combined page). Misaligned spreads will need to make the preceding page display alone
    """
    def __init__(self, name: str, settings, oldobj = None):
        super().__init__(name, settings, oldobj)

    def is_grouped(self):
        return True


class WebtoonCanvas(Canvas):
    """A canvas that displays all images (at the same width) at once, on top of each other. Intended for the display of Webtoons
    If a 90 or 270 degree rotation is used, this needs to instead display everything side by side.
    The point is that everything is displayed as if it were a single, concatenated image.
    """
    def __init__(self, name: str, settings, oldobj = None):
        super().__init__(name, settings, oldobj)

    def is_grouped(self):
        return True


class WallpaperCanvas(Canvas):
    """ Special canvas used for the wallpaper dialog. This is completely separate from the display canvas
    It includes some additional fit modes that don't make sense for the standard image display.
    """
    def __init__(self, name: str, settings):
        super().__init__(name, settings)
        self.tiled = False
        #Wallpaper canvas won't include settings.
        self._get_str_setting = lambda x: ''
        self._get_int_setting = lambda x: 0
        self._get_bool_setting = lambda x: False

    def paint(self, dc):
        if not self.img:
            return

        #Wallpaper can additionally be tiled.
        if self.tiled:
            start_x = self.left % self.width
            if start_x > 0:
                start_x -= self.width
            start_y = self.top % self.height
            if start_y > 0:
                start_y -= self.height
            for x in range(start_x, self.view_width, self.width):
                for y in range(start_y, self.view_height, self.height):
                    self.img.paint(dc, x, y)
        else:
            super().paint(dc)

    def set_zoom_by_fit_type(self, fit_type: FitSettings.WallpaperFitType, scr_w = -1):
        #The wallpaper fit uses a different set of options.
        if not self.img:
            return

        view_w = self.view_width
        view_h = self.view_height
        img_w = self.img.base_width
        img_h = self.img.base_height
        self.tiled = False

        if fit_type == FitSettings.WallpaperFitType.SCREEN_CROP_EXCESS:
            if img_w / float(img_h) > view_w / float(view_h):
                factor = rescale_by_size_factor(img_w, img_h, 0, view_h)
            else:
                factor = rescale_by_size_factor(img_w, img_h, view_w, 0)
        elif fit_type == FitSettings.WallpaperFitType.SCREEN_SHOW_ALL:
            factor = rescale_by_size_factor(img_w, img_h, view_w, view_h)
        elif fit_type == FitSettings.WallpaperFitType.SCREEN_NONE:
            assert scr_w != -1, 'Screen width not specified'
            factor = view_w / float(scr_w)
        elif fit_type == FitSettings.WallpaperFitType.TILED:
            assert scr_w != -1, 'Screen width not specified'
            factor = view_w / float(scr_w)

            self.tiled = True
        else:
            assert False, 'Invalid fit type: ' + str(fit_type)

        self.zoom = factor
        if self.tiled:
            self.left = self.top = 0
        else:
            self.center()
        Publisher.sendMessage(f'{self.name}.fit.changed', FitType=fit_type)
    #


class PaintedRegion(object):
    def __init__(self):
        self.left = self.top = self.width = self.height = -1
