from quivilib.model.canvas.canvas import BaseCanvas
from quivilib.model.commandenum import FitSettings
from quivilib.util import rescale_by_size_factor


class SpreadPageCanvas(BaseCanvas):
    """A canvas that displays a single image, but attempts to detect if it is two pages joined in one image (a "spread")
    If it does appear to be a spread, for auto-zoom calculations, treat the width as half the actual width.
    This will make one of the pages display full-size and require scrolling to see the other page.
    """
    def __init__(self, name: str, settings, oldobj: BaseCanvas|None = None):
        super().__init__(name, settings, oldobj)

    def set_zoom_by_fit_type(self, fit_type: FitSettings.FitType | int, scr_w=-1):
        if not self.img:
            return
        view_w = self.view_width
        view_h = self.view_height
        img_w = self.img.base_width
        img_h = self.img.base_height
        is_spread = False
        if self.is_spread(self.img):
            img_w = (img_w + 1) // 2
            # Used for status bar updates. Will be reported even if it doesn't matter (e.g. fit height). Is this bad?
            is_spread = True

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
        self._sendMessage(f'{self.name}.fit.changed', FitType=fit_type)
