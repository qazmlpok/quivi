import logging
import os
import traceback
from threading import Thread, Lock, Semaphore

import wx
from pubsub import pub as Publisher

from quivilib import meta
from quivilib.interface.imagehandler import ImageHandler
from quivilib.model import image
from quivilib.model.container import Item, ItemType
from quivilib.model.container.base import BaseContainer
from quivilib.util import DebugTimer

log = logging.getLogger('cache')
log.setLevel(logging.ERROR)


class ImageCacheLoadRequest(object):
    """ Data class containing the necessary information for loading an image
    i.e. the physical path.
    """

    def __init__(self, container: BaseContainer, item: Item) -> None:
        self.container = container
        self.item = item
        self.path = item.path

    def __eq__(self, other: object):
        if not other:
            return False
        if not isinstance(other, ImageCacheLoadRequest):
            return NotImplemented
        cont_eq = (self.container is other.container)
        item_eq = (self.item == other.item)
        return cont_eq and item_eq
    def __hash__(self):
        return hash((self.container, self.item,))
    def __ne__(self, other):
        return not self == other
    def __repr__(self):
        return f'<ImageCacheLoadRequest: {self.path}>'


class ImageCacheLoaded(ImageCacheLoadRequest):
    """ An ImageCacheLoadRequest that has an actual image loaded.
    """
    def __init__(self, src: ImageCacheLoadRequest, settings) -> None:
        super().__init__(src.container, src.item)
        self.item_index = self.container.items.index(self.item)
        f = self.container.open_image(self.item_index)
        assert f is not None, "Failed to open image from container"
        # can't use "with" because not every file-like object used here supports it
        try:
            with DebugTimer(f'Cache: {self.path.name}'):
                img = image.open_img(f, self.path, delay=True)
        finally:
            f.close()
        self.img: ImageHandler = img

    def drop(self):
        """Called when an item is dropped from the cache."""
        self.img.close()
        self.img = None # type: ignore[assignment]


class ContainerImageSizeRequest:
    """Data class representing a request to load the image sizes (i.e. Width x Height) of every image within a container"""
    def __init__(self, container: BaseContainer) -> None:
        self.container = container
    def __eq__(self, other: object):
        if not other:
            return False
        if not isinstance(other, ContainerImageSizeRequest):
            return NotImplemented
        return (self.container is other.container)
    def __hash__(self):
        return hash(self.container)
    def __ne__(self, other):
        return not self == other
    def __repr__(self):
        return f'<ImageCacheLoadRequest: {self.container.name}>'


class ImageCache(object):
    def __init__(self, settings) -> None:
        self.settings = settings
        self.shutdown = False
        self.semaphore = Semaphore(0)
        self.processing_request: ImageCacheLoadRequest | None = None
        self.thread = Thread(target=self.run, daemon=True)
        #Queue (Requests to load an image)
        self.queue: list[ImageCacheLoadRequest] = []
        self.q_lock = Lock()
        #Cache (Fully loaded images)
        self.cache: list[ImageCacheLoaded] = []
        self.c_lock = Lock()
        #Size (Metadata of images only)
        self.s_lock = Lock()
        self.size_queue: list[ContainerImageSizeRequest] = []
        #Currently only WxH is stored, but there could be more useful metadata. Maybe.
        #The queue should be mixed types: either "load one/few images" or "load every image"
        self.image_sizes:dict[int, tuple[int, int]] = {}
        self.current_container: BaseContainer | None = None

        #Subscriptions
        Publisher.subscribe(self.on_load_image, 'cache.load_image')
        Publisher.subscribe(self.get_image_sizes, 'cache.get_image_sizes')
        Publisher.subscribe(self.on_clear_pending, 'cache.clear_pending')
        Publisher.subscribe(self.on_flush, 'cache.flush')
        Publisher.subscribe(self.on_program_closed, 'program.closed')
        Publisher.subscribe(self.on_container_moved, 'cache.move_file')
        Publisher.subscribe(self.on_evict, 'cache.evict')

        self.thread.start()

    def on_load_image(self, *, request: ImageCacheLoadRequest, preload=False) -> None:
        """Add a ImageCacheLoadRequest to the queue.
        If the image is already in the cache, immediately send the image_loaded message instead.
        Invoked by message passing.
        """
        hit = False
        with self.c_lock:
            for req in self.cache:
                if req == request:
                    log.debug(f'main: cache HIT   -- {request.path}')
                    self.notify_image_loaded(req)
                    hit = True
                    if not preload:
                        #Remove and then re-add the request so it is at the back of the queue.
                        #Only do this for actual loads, not preload fetch requests.
                        self.cache.remove(req)
                        self.cache.insert(0, req)
                    break
        if not hit and request != self.processing_request:
            log.debug(f'main: cache MISS   -- {request.path}')
            self._put_request(request)

    def get_image_sizes(self, request: ContainerImageSizeRequest):
        """Add a request to load the image dimensions for every image within the container.
        This requires opening the images, but not loading the bitmap data."""
        with self.s_lock:
            self.size_queue.insert(0, request)
    def on_image_loaded(self, request: ImageCacheLoaded) -> None:
        """ Called by the forked thread after the image is loaded. Handles the queue and message passing.
        """
        with self.c_lock:
            if len(self.cache) >= meta.CACHE_SIZE:
                removed = self.cache.pop()
                removed.drop()
                self.notify_cache_removed(removed)
                log.debug(f'main: removed cache {removed.path}')
                del removed
            self.cache.insert(0, request)
            request.img.delayed_load()
            self.record_img_size(request)
            self.notify_image_loaded(request)

    def set_container(self, new_cont: BaseContainer):
        """Change the current container if appropriate. Clears out the size cache if done. Does nothing if called with the current container.
        Call within an s_lock block.
        """
        if self.current_container is not new_cont:
            log.debug(f"main: New container loaded.")
            self.image_sizes.clear()
            self.current_container = new_cont

    def record_img_size(self, request: ImageCacheLoaded) -> None:
        """Sets the current container. Used for tracking image metadata - if the container changes, dump all records.
        The image cache is capable of holding images from multiple containers, but in practice only one is open at a time.
        """
        new_cont = request.container
        img = request.img
        with self.s_lock:
            self.set_container(new_cont)
            #Do not overwrite old values. base_width still takes rotation into account, which will probably cause problems...
            if request.item_index not in self.image_sizes:
                self.image_sizes[request.item_index] = (img.base_width, img.base_height,)
                log.debug(f"main: img {request.item_index} ({request.path}) dimensions: {img.base_width}x{img.base_height}")
            print("Currently", self.image_sizes)
    def on_flush(self) -> None:
        """ Clear out the cache.
        Invoked by message passing.
        TODO: This does not clear out the queue. Shouldn't it?
        """
        with self.c_lock:
            for x in self.cache:
                x.drop()
            self.cache.clear()
            log.debug('main: cleared cache')

    def notify_image_loaded(self, request: ImageCacheLoaded) -> None:
        """ Send message notifying of load completion.
        """
        Publisher.sendMessage('cache.image_loaded', request=request)

    def notify_image_load_error(self, request: ImageCacheLoadRequest, exception, tb) -> None:
        """ Send message notifying of load failure.
        """
        Publisher.sendMessage('cache.image_load_error', request=request, exception=exception, tb=tb)

    def notify_cache_removed(self, request: ImageCacheLoadRequest) -> None:
        """ Send message notifying of removal from cache (i.e. due to hitting the size limit).
        This is only used by the debug window, so do nothing in a packaged build.
        """
        if __debug__:
            Publisher.sendMessage('cache.image_removed', request=request)

    def _put_request(self, request: ImageCacheLoadRequest) -> None:
        with self.q_lock:
            if request not in self.queue:
                log.debug('main: inserting request')
                self.queue.insert(0, request)
                log.debug('main: releasing...')
                self.semaphore.release()

    def on_clear_pending(self, *, request: ImageCacheLoadRequest | None = None) -> None:
        """ Clear out the processing queue. parameter is passed in but not used.
        Runs on program close and invoked by message passing.
        """
        with self.q_lock:
            self.queue.clear()

    def on_program_closed(self, *, settings_lst=None) -> None:
        """Cleanup thread during program close.
        Invoked by message passing.
        """
        log.debug('main: on closed')
        # log.debug('main: clearing pending...')
        self.on_clear_pending()
        self.shutdown = True
        log.debug('main: releasing...')
        self.semaphore.release()
        log.debug('main: joining...')
        self.thread.join()

    def on_container_moved(self, *, old_cont: BaseContainer, new_cont: BaseContainer):
        """ Special operation for when moving the open container from one folder to another
        This requires re-opening the container, which means old cache entries won't be found
        NOTE - this modifies the objects. The objects implement __hash__.
        The current cache uses a list, but if this is changed to a dict, the objects need to be
        removed and re-added. __hash__ is only called once during insertion.
        """
        with self.c_lock:
            for c in self.cache:
                if c.container == old_cont:
                    log.debug('cache: Modifying cache container value...')
                    c.container = new_cont
        with self.q_lock:
            for q in self.queue:
                if q.container == old_cont:
                    log.debug('cache: Modifying queue container value...')
                    q.container = new_cont
        if self.current_container is old_cont:
            self.current_container = new_cont

    def on_evict(self, *, img: ImageHandler):
        """Forcibly remove an item from the cache.
        Currently only called when manually closing an image. The cache keeps a reference and shouldn't."""
        with self.c_lock:
            for c in self.cache:
                if c.img is img:
                    log.debug(f"cache: Evicting {c.path}")
                    #Assumption: This is only called for a closed image, so don't call close again.
                    self.cache.remove(c)
                    return
            log.debug(f"cache: Failed to evict requested image.")

    #region Background Thread
    def run(self) -> None:
        """ Main thread loop for the forked thread.
        """
        log.debug('thread: running...')
        while True:
            log.debug('thread: acquiring...')
            # Block until something has been added (main thread releases; this thread acquires)
            self.semaphore.acquire()
            if self.shutdown:
                # Terminate thread if shutdown is triggered
                return
            log.debug('thread: acquired. reading request...')
            while True:
                img_req = self.load_single_image()
                size_req = self.load_size_request()
                if not img_req and not size_req:
                    break

    def load_single_image(self):
        """Runs in the forked thread. Load a single image from the request queue and add to the cache.
        Returns True if there was a request to load (meaning there is potentially more work to do)
        """
        with self.q_lock:
            if not self.queue:
                log.debug('thread: queue empty')
                return False
            req = self.queue.pop()
        self.processing_request = req
        e, tb = None, None
        try:
            log.debug('thread: running request...')
            # Convert the request to a Loaded image.
            loaded = ImageCacheLoaded(req, self.settings)
            log.debug('thread: request processed, notifying')
            wx.CallAfter(self.on_image_loaded, loaded)
            log.debug('thread: request processed notified')
        except Exception as ex:
            tb = traceback.format_exc()
            log.debug('thread: request raised an exception')
            e = ex
            # log.debug(tb)
        finally:
            self.processing_request = None
        if tb:
            wx.CallAfter(self.notify_image_load_error, req, e, tb)
        # Ignores success of the request, only that there was a request.
        return True
    #endregion

    def load_size_request(self):
        with self.s_lock:
            if not self.size_queue:
                log.debug('thread: Size queue empty')
                return False
            req = self.size_queue.pop()
            #self.processing request?
            if isinstance(req, ContainerImageSizeRequest):
                self.load_all_image_sizes(req)
                return True
            return False

    def load_all_image_sizes(self, request: ContainerImageSizeRequest):
        """Load every image within the specified container.
        Must be called within an s_lock block.
        """
        cont = request.container
        self.set_container(cont)
        with DebugTimer(f"Opening all {len(cont.items)} images in container {os.path.basename(cont.name)}"):
            for idx, item in enumerate(cont.items):
                if item.typ != ItemType.IMAGE:
                    continue
                if idx in self.image_sizes:
                    continue
                f = cont.open_image(idx)
                assert f is not None, "Failed to open image from container"
                #can't use "with" because not every file-like object used here supports it
                try:
                    dim = image.get_img_dimensions(f, item.path)
                    self.image_sizes[idx] = dim
                    log.debug(f"thread: img {idx} ({item.path}) dimensions: {dim[0]}x{dim[1]}")
                finally:
                    f.close()
    #---
    # Timing: This takes a handful of ms for files on disk, which makes sense. Filesize doesn't seem to matter (probably - low overall time confuses thing, but it doesn't really matter).
    # For zip files, this can easily take upwards a second, depending on filesize. More files does mean more time, but the actual filesize is a bigger concern
    # Format also matters - webp takes a long time, png is instant. (A quick reading suggests width is not in the file header like with PNG)
    # 1s of locking display is definitely too long, so this should only be done if necessary.
    # --- it occurs to me that "load all" isn't necessary for a jump, I need "load up to x"
    # - This is a two part thing. "Load images up to index X (because it's jumping to X), plus an additional 1000 height (because the canvas is 1k px)
    #So, TODO: Add that.
    #Numbers (first 3 are the same, but different formats)
    #Folder:                    Opening all 61 images in container _ took: 4.4ms.
    #Zip:                       Opening all 61 images in container _ took: 165.5ms.     3ms avg
    #Folder, Webp:              Opening all 60 images in container webp took: 54.2ms.   1ms avg
    #zip, huge files:           Opening all 41 images in container Massive memory.zip took: 821.2ms.        20ms avg
    #Same files, folder:        Opening all 41 images in container Massive memory took: 4.1ms.
    #zip, huge animated files:  Opening all 36 images in container _ took: 174.8ms.     5ms avg
    #rar:                       Opening all 19 images in container _ took: 138.8ms.     7.3ms avg
    # ---
    # Zipfile times are reduced to about 1/10 after switching from read() to open(). Still slower than fs, but not by as much. rar didn't behave.
    # Keep the delay plan. First load in particular will take longer than these times show. And rar/webp are still comparatively slow.
    # ---
    # When slow-loading, I'm thinking it should be a duration based thing. Start a timer. Load one image. If duration under 10ms, keep loading.
    # Once 10ms is reached, push the request back onto the queue. Listen to the 1s pulse and have that release the semaphor.
    #10ms is trivial time to wait so it won't interfere with image loading, but should still load 5 or so images every second.
    #Even that is probably excessively caution so make sure it's easily configured.