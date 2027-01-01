import logging
import os
from collections.abc import Callable
from typing import Any, IO, Self, List

import wx
from PIL import Image

from quivilib.interface.imagehandler import ImageHandlerBase, AnimatedImage, BaseImageProt, AnimationFrame, ImageHandler

log: logging.Logger = logging.getLogger('pil')
#PIL has its own logging that's typically not relevant.
logging.getLogger("PIL").setLevel(logging.ERROR)


class PilWrapper(BaseImageProt):
    """ Wrapper class; used to store image data.
    Adds a few functions to be consistent with FreeImage.
    TODO: Add With support. Add an IsTemp to allow automatic disposal.
    some methods may create a temporary object, which can just be removed automatically.
    """
    @classmethod
    def allocate(cls: type[Self], width: int, height: int, bpp: int, red_mask=0, green_mask=0, blue_mask=0) -> 'PilWrapper':
        #*_mask is for FI compatibility; they will be ignored.
        #Should be 8-bit monochrome
        #Note - this will only ever actually be called with 24
        mode = 'L'
        if bpp == 32:
            mode = 'RGBA'
        elif bpp == 24:
            mode = 'RGB'
        img = Image.new(mode, size=(width, height))
        return PilWrapper(img)
    def AllocateNew(self, *args, **kwargs) -> BaseImageProt:
        """ Forward to static implementation. Needed for polymorphism.
        """
        return PilWrapper.allocate(*args, **kwargs)
        
    def __init__(self, img: Image.Image) -> None:
        self.img = img
        self.width = img.width
        self.height = img.height

    #TODO: Get rid of getattr and add manual accessors. Or restrict it. Any method that returns Image needs to return PilWrapper or things go bad.
    def __getattr__(self, name):
        return getattr(self.img, name)
        
    def getData(self) -> tuple[int, int, bytes]:
        b = self.img.tobytes()
        return (self.width, self.height, b)
    def maybeConvert32bit(self) -> BaseImageProt:
        if self.img.mode != 'RGB':
            return PilWrapper(self.img.convert('RGB'))
        return self
    def convert_to_raw_bits(self, width_bytes=None) -> bytearray:
        #width_bytes is ignored. Should it be?
        im = self.img
        if 'A' not in im.getbands():
            im = im.copy()
            im.putalpha(256)
        arr = bytearray(im.tobytes('raw', 'BGRa'))
        if im is not self.img:
            im.close()
        return arr
    def tobytes(self):
        return self.img.tobytes()
    #Image operations; this needs to have the same interface as FI.
    def rescale(self, width: int, height: int) -> 'PilWrapper':
        #I think this needs to return self if the width/height are the same.
        img = self.img.resize((width, height), Image.Resampling.BICUBIC)
        return PilWrapper(img)
    def transpose(self, method: Image.Transpose) -> 'PilWrapper':
        img = self.img.transpose(method)
        return PilWrapper(img)
    def fill(self, color) -> None:
        (r, g, b) = color
        img = self.img
        img.paste( (r,g,b), (0, 0, img.size[0], img.size[1]))
    def convert(self, *args, **kwargs) -> 'PilWrapper':
        return PilWrapper(self.img.convert(*args, **kwargs))

    def paste(self, src, left: int, top: int, alpha: int = 256) -> None:
        #I honestly have no idea what the FI code is doing or if it's needed.
        img = self.img
        srcimg = src.img
        img.paste(srcimg, (left, top, srcimg.size[0] + left, srcimg.size[1] + top))

    def copy_region(self, left: int, top: int, right: int, bottom: int) -> BaseImageProt:
        #The freeimage copy function will also crop. PIL's copy is just a straight copy.
        img = self.img
        copy = img.crop((left, top, right, bottom,))
        return PilWrapper(copy)
    def save_bitmap(self, path: str):
        #FI needs a constant; this is exposed as a separate member for compatibility
        self.save(path)
    def save(self, path: str) -> None:
        #Type will be determined by path; there's no need to specify manually.
        self.img.save(path)
    def close(self):
        if self.img:
            self.img.close()
            self.img = None
    def __del__(self) -> None:
        if self.img:
            del self.img

class PilImage(ImageHandlerBase):
    # Used to convert 16-bit int precision images to 8-bit.
    # PIL's behavior is to truncate, which is not useful.
    # Remove this if that ever changes. It's been reported, and it sounds like they
    # stopped truncating, but it's still doing it.
    @staticmethod
    def lookup(x: int):
        return x / 256

    @staticmethod
    def _to_32(img: PilWrapper):
        """Does the conversion steps to ensure img is 32 bit RGB. May return the input."""
        if img.mode[0] == 'I':  # 16-bit precision
            img = PilWrapper(img.point(PilImage.lookup, 'RGB'))
        elif img.mode != 'RGB':
            img = img.convert('RGB')
        return img

    @classmethod
    def OpenImage(cls, f: IO[bytes], path: str, delay=False, convert_to_32=True) -> PilWrapper:
        origimg = img = PilWrapper(Image.open(f))

        if convert_to_32:
            img = PilImage._to_32(img)
        if origimg is not img:
            origimg.close()
        return img

    @classmethod
    def CreateImage(cls, f:IO[bytes], path:str, delay=False) -> ImageHandler:
        img = cls.OpenImage(f, path, delay, convert_to_32=False)
        #getattr is mandatory because is_animated is only defined for plugins that support animation.
        animated = getattr(img, "is_animated", False)
        if (animated):
            return AnimatedPilImage(img, path, delay)

        origimg = img
        img = PilImage._to_32(img)
        if origimg is not img:
            origimg.close()
        return PilImage(img, path, delay=delay)

    @classmethod
    def get_img_dimensions(cls, f: IO[bytes], path: str) -> tuple[int, int]:
        img = Image.open(f)
        return (img.size[0], img.size[1])

    def __init__(self, img: PilWrapper, path: str, delay=False) -> None:
        self.delay = delay
        self.img_path = path

        self.bmp: wx.Bitmap | bytes = None
        
        self._original_width = self.width = img.size[0]
        self._original_height = self.height = img.size[1]
        
        self.img = img
        self.zoomed_bmp: wx.Bitmap|None = None
        self.delayed_bmp: tuple[int, int, bytes]|None = None
        self.rotation = 0

    def load_for_display(self) -> None:
        # Called after the constructor but before the img is closed.
        self.bmp = self._img_to_bmp(self.img)

    def getImg(self) -> BaseImageProt:
        return self.img

    def get_display_bmp(self):
        return self.zoomed_bmp if self.zoomed_bmp else self.bmp

    def copy(self) -> ImageHandler:
        copy = self.img.img.copy()
        return PilImage(PilWrapper(copy), self.img_path)
        
    def delayed_load(self) -> None:
        if not self.delay:
            log.debug("delayed_load was called but delay was off")
            return
        assert isinstance(self.bmp, bytes)
        self.bmp = wx.Bitmap.FromBuffer(self.img.size[0], self.img.size[1], self.bmp)
        if self.delayed_bmp:
            w, h, s = self.delayed_bmp
            self.zoomed_bmp = wx.Bitmap.FromBuffer(w, h, s)
            self.delayed_bmp = None
        self.delay = False
    
    def _img_to_bmp(self, img: Image.Image|PilWrapper):
        s = img.tobytes()
        if self.delay:
            return s
        else:
            return wx.Bitmap.FromBuffer(img.size[0], img.size[1], s)
    
    def rescale(self, width: int, height: int) -> BaseImageProt:
        #Wrapper (needed for Cairo)
        return self.img.rescale(width, height)
    def resize(self, width: int, height: int) -> None:
        if self.base_width == width and self.base_height == height:
            self.zoomed_bmp = None
        else:
            wrapper = self.img.rescale(width, height)
            (w, h, s) = wrapper.getData()
            if self.delay:
                #TODO: Consider always making the delayed load a tuple and always use _img_to_bmp
                self.delayed_bmp = (w, h, s)
            else:
                self.zoomed_bmp = wx.Bitmap.FromBuffer(w, h, s)
        self.width = width
        self.height = height

    def _do_rotate(self, clockwise: int) -> None:
        self.img = self.img.transpose(Image.Transpose.ROTATE_90 if clockwise else Image.Transpose.ROTATE_270)
        #Update the bmp
        self.bmp = self._img_to_bmp(self.img)
        #Rotate the stored dimensions for any future/current zoom operations
        self.width, self.height = (self.height, self.width)
        
    def paint(self, dc: wx.DC, x: int, y: int) -> None:
        if self.delay:
            log.error("paint called but image was not loaded")
            return
        bmp = self.get_display_bmp()
        dc.DrawBitmap(bmp, x, y)

    def create_thumbnail(self, width: int, height: int, delay: bool) -> wx.Bitmap|Callable[[],wx.Bitmap]:
        (width, height) = self.get_thumbnail_size(width, height)
        img = self.img.img.resize((width, height), Image.Resampling.BICUBIC)
        bmp = wx.Bitmap.FromBuffer(width, height, img.tobytes())
        #TODO: Implement delayed_fn. See freeimage.
        return bmp

    def close(self) -> None:
        if self.img:
            self.img.close()
            self.img = None
        # I don't see a close method on wx.Bitmap
        self.bmp = None # type: ignore[assignment]
        self.zoomed_bmp = None
        self.delayed_bmp = None

    @staticmethod
    def _get_extensions() -> list[str]:
        return [x.casefold() for x in Image.registered_extensions().keys()]
    ext_list: Any = _get_extensions()
    
    @staticmethod
    def extensions():
        return PilImage.ext_list


class AnimatedPilImage(PilImage, AnimatedImage):
    def __init__(self, img: PilWrapper, path: str, delay=False) -> None:
        # This doesn't call PilImage init to avoid some double bmp use.
        self.delay = delay
        self.img_path = path
        self._original_width = self.width = img.size[0]
        self._original_height = self.height = img.size[1]
        self.rotation = 0

        ext = os.path.splitext(path)[1]

        #This is number of times it should play, not a bool.
        loop = AnimatedPilImage.get_play_count(img.info, ext)
        count: int = img.n_frames
        frame_delays = [0] * count
        frames: List[AnimationFrame] = [None] * count # type: ignore[assignment]
        #Get the img and delay data. This requires using img.seek to select each individual frame.
        for i in range(count):
            img.seek(i)
            # WebP does not populate `info` until the image is loaded, so calling load() is mandatory.
            # This method is idempotent so there's no harm in an early call.
            img.load()
            delay = self.duration_to_time(img.info.get('duration', 100))
            frame_delays[i] = delay
            frame = img

            if img.mode != 'RGB':
                frame = frame.convert('RGB')
                def fn(me: AnimationFrame):
                    pimg: PilWrapper = me.img # type: ignore[assignment]
                    return pimg
            else:
                def fn(me: AnimationFrame):
                    pimg: PilWrapper = me.img # type: ignore[assignment]
                    pimg.seek(me.idx)
                    return pimg

            frame_obj = AnimationFrame(frame, fn, self.get_bitmap_impl, delay, i)
            frames[i] = frame_obj
        img.seek(0)
        AnimatedImage.__init__(self, frames, loop)

        #self.bmp is still needed for some operations (clipboard/wallpaper I think). This should be made lazy.
        self.bmp: wx.Bitmap
        if not delay:
            self.bmp = frames[0].get_bitmap()

        #Just the first frame.
        self.img = PilImage._to_32(PilWrapper(img.copy()))
        self.zoomed_bmp: wx.Bitmap | None = None
        self.delayed_bmp: tuple[int, int, bytes] | None = None

    @staticmethod
    def get_play_count(info: dict, ext: str) -> int:
        """Determines the number of times to play an animated image. 0 = forever.
        For webp/png, this is straightforward: It's just the value of loop.
        For GIFs, it is loop + 1. If loop is missing entirely (and not merely set to 0), play once.
        Note that saving an image using PIL will not standardize this - loop=1 plays twice as gif, once otherwise.
        """
        if not 'loop' in info:
            return 1
        loop = int(info.get('loop', 0))
        if loop == 0:
            return 0

        if ext == '.gif':
            return loop + 1
        return loop

    @staticmethod
    def get_bitmap_impl(img: PilWrapper) -> wx.Bitmap:
        # If the img was converted, don't seek. If it wasn't, seek. This function is set up in init.
        return wx.Bitmap.FromBuffer(img.width, img.height, img.tobytes())

    def delayed_load(self) -> None:
        if not self.delay:
            log.debug("delayed_load was called but delay was off")
            return

        for i in range(self.frame_count):
            self.frames[i].get_bitmap()

        self.bmp = self.frames[0].get_bitmap()
        self.delay = False

    def get_display_bmp(self):
        #Animated images just won't support zooming, at least unless cairo can be used.
        return AnimatedImage.get_display_bmp(self)

    def load_for_display(self) -> None:
        for x in self.frames:
            x.get_bitmap()
        bmp = self.frames[0].bitmap
        if bmp is not None:
            self.bmp = bmp
        else:
            assert False

    #Disallow
    def resize(self, width: int, height: int) -> None:
        pass
    def _do_rotate(self, clockwise: int) -> None:
        pass
