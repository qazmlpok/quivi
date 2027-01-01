import logging as log
import traceback
from pathlib import Path
from typing import IO

from quivilib import meta
from quivilib.interface.imagehandler import ImageHandler, SecondaryImageHandler

IMG_CLASSES: list[type[SecondaryImageHandler]] = []
IMG_LOAD_CLASSES: list[type[ImageHandler]] = []

if meta.USE_CAIRO:
    from quivilib.model.image.cairo import CairoImage
    IMG_CLASSES.append(CairoImage)
if meta.USE_PIL:
    from quivilib.model.image.pil import PilImage
    IMG_LOAD_CLASSES.append(PilImage)
if meta.USE_FREEIMAGE:
    from quivilib.model.image.freeimage import FreeImage
    IMG_LOAD_CLASSES.append(FreeImage)


supported_extensions = []
def get_supported_extensions():
    exts = []
    if meta.USE_FREEIMAGE:
        from pyfreeimage import library
        exts += library.load().get_readable_extensions()
    if meta.USE_PIL:
        #PIL.Image.registered_extensions(). This is a curated list.
        exts += ['.bmp', '.cur', '.dcx', '.fli', '.flc', '.fpx', '.gbr', '.gif', 
                 '.ico', '.im', '.imt', '.jpg', '.jpeg', '.pcd', '.pcx', '.png', '.apng',
                 #JPEG 2000. No JPEG XL support yet.
                 '.j2c', '.j2k', '.jfif', '.jp2', '.jpc', '.jpe', '.jpf', '.jpx',
                 '.ppm', '.pbm', '.pgm', '.sgi', '.tga', '.tif', '.tiff', '.xmb',
                 '.webp', '.xpm']
    return list(set(exts))

supported_extensions = get_supported_extensions()


def open_base_image(f: IO[bytes], path: Path, delay=False):
    """Return a PIL/FreeImage image, without the additional logic provided by an ImageHandler
    Used for thumbnail generation and wallpaper - the extra baggage, including wx.Bitmap, is not needed."""
    ext = path.suffix.casefold()
    img = None
    for cls in IMG_LOAD_CLASSES:
        if not ext in cls.extensions():
            log.debug(f"Skip {cls} - no support for {ext}")
            continue
        try:
            img = cls.OpenImage(f, str(path), delay=delay)
            break
        except Exception:
            if IMG_LOAD_CLASSES[-1] is cls:
                raise
            else:
                log.debug(traceback.format_exc())
    if img is not None:
        return img
    raise Exception(f"Could not open {path} (unsupported extension?)")

def open_img(f: IO[bytes], path: Path, delay=False) -> ImageHandler:
    """ Open the provided filehandle/path as an image.
    Wraps the image in a Cairo object if USE_CAIRO is True
    (This would also use GDI on Windows, if GDI was still supported)
    """
    ext = path.suffix
    img = open_direct(f, path, delay)
    for cls in IMG_CLASSES:
        try:
            img2 = cls.CreateWrappedImage(src=img, delay=delay)
            img = img2
            break
        except Exception:
            log.debug(traceback.format_exc())
    img.load_for_display()
    return img

def open_direct(f: IO[bytes], path: Path, delay=False) -> ImageHandler:
    """ Open the provided filehandle/path as an image.
    PIL/Freeimage is used to open the image, depending on configuration.
    """
    ext = path.suffix.casefold()
    img = None
    for cls in IMG_LOAD_CLASSES:
        if not ext in cls.extensions():
            log.debug(f"Skip {cls} - no support for {ext}")
            continue
        try:
            img = cls.CreateImage(f, str(path), delay=delay)
            break
        except Exception:
            if IMG_LOAD_CLASSES[-1] is cls:
                raise
            else:
                log.debug(traceback.format_exc())
    if img is not None:
        return img
    raise Exception(f"Could not open {path} (unsupported extension?)")

def get_img_dimensions(f: IO[bytes], path: Path) -> tuple[int, int]:
    """Open the image using an appropriate direct img loader, but only load in metadata and not the full bitmap data"""
    ext = path.suffix.casefold()
    img = None
    for cls in IMG_LOAD_CLASSES:
        if not ext in cls.extensions():
            log.debug(f"Skip {cls} - no support for {ext}")
            continue
        try:
            img = cls.get_img_dimensions(f, str(path))
            break
        except Exception:
            if IMG_LOAD_CLASSES[-1] is cls:
                raise
            else:
                log.debug(traceback.format_exc())
    if img is not None:
        return img
    raise Exception(f"Could not open {path} (unsupported extension?)")
