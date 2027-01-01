import logging
import os
from pathlib import Path
from typing import Any

import wx
from pubsub import pub as Publisher

from quivilib import meta
from quivilib.control.cache import ImageCacheLoadRequest, ContainerImageSizeRequest
from quivilib.i18n import _
from quivilib.meta import PATH_SEP
from quivilib.model import App
from quivilib.model.container import ItemType, get_supported_extensions as get_supported_container_extensions, SortOrder, Item
from quivilib.model.container.base import BaseContainer
from quivilib.model.container.compressed import CompressedContainer
from quivilib.model.container.directory import DirectoryContainer
from quivilib.model.favorites import Favorite
from quivilib.model.image import get_supported_extensions as get_supported_image_extensions
from quivilib.util import DebugTimer

log = logging.getLogger('control.file_list')


def _ask_delete_favorite(window, path: Path):
    dlg = wx.MessageDialog(window, _('''The file or directory "%s" couldn't be found. Remove the favorite?''') % path.name,
                           _("Favorite not found"), wx.YES_NO | wx.ICON_QUESTION)
    res = dlg.ShowModal()
    dlg.Destroy()
    return res

#Filelist is what controls navigation. The 'next' command (`select_next`) goes here.
#This means filelist also needs to be subclassed (unless I want to rewrite everything, which I don't).
#This should only need 3: Basic, Dual, Infinite. Spread/not are both single page.
#Dual: On opening a container, check resolution of everything. Divide into groups. page 1 is a group; spreads are a group; otherwise a group is 2 pages.
#Infinite: ???
#Navigating in dual requires advancing a group and notifying that two images are available
#Most navigation in webtoon will be via scrollwheel. This means the _view_ is responsible for requesting images - they must be loaded before they're visible for seamless display
# ... which means double message passing, basically.
#Something needs to track the dimensions (at least height) of all images, so the view can say "user jumped to height 10,000 - I need the visible images"
#(Zoom is gonna mess with that. Sigh).

#Don't make subclasses. I think I do need a "mode" state thing.
#When switching canvas types, fire a message that tells the filelist how to work.
#_every_ method of selecting an item in dual page made needs to potentially open the next page,
#and the next/prev behavior differs based on mode. That's easier, because I _think_ only one function relies on current selection
#-No, that won't work well for webtoon mode. It requires knowledge of the canvas.
#Since it needs to say how much extra height is needed.
#Does it need to work for webtoon mode?

#The first thing to do is _probably_ to just calculate and store all of the dimensions, which I currently have no way to do.

class FileListController(object):
    """Manages the currently opened container (i.e. a zipfile or a directory).
    Not directly displayed but sends messages to the list_ctrl and other widgets.
    There is always exactly one open container. The container may contain no images.
    The container may also be a zip nested within another zip, but from this class's perspective that's only one file.
    """
    def __init__(self, model: App, start_container: BaseContainer):
        self.model = model
        self._selected_item: Item | None = None
        Publisher.subscribe(self.on_file_list_activated, 'file_list.activated')
        Publisher.subscribe(self.on_file_list_selected, 'file_list.selected')
        Publisher.subscribe(self.on_file_list_column_clicked, 'file_list.column_clicked')
        Publisher.subscribe(self.on_file_list_begin_drag, 'file_list.begin_drag')
        Publisher.subscribe(self.on_favorite_open, 'favorite.open')
        Publisher.subscribe(self.on_container_item_changed, 'container.item.changed')
        Publisher.subscribe(self.on_file_dropped, 'file.dropped')
        Publisher.subscribe(self.on_move_file, 'file_list.move_file')
        Publisher.subscribe(self.on_select_next, 'file_list.navigate_page')
        self.pending_request = None
        self._last_opened_item = None
        "Used to determine _direction"
        self._direction = 1
        "1 if moving forwards, -1 if moving backwards. Used for cache preloading"
        self.show_hidden = False
        self._set_container(start_container)
        
    def on_file_list_activated(self, *, index: int):
        container = self.model.container
        item = container.items[index]
        if item.typ == ItemType.PARENT:
            self.open_parent()
        elif item.typ != ItemType.IMAGE:
            opened = container.open_container(index)
            if opened:
                self._set_container(opened)
            
    def on_file_list_selected(self, *, index: int):
        container = self.model.container
        self.set_selection(index)
        if container.items[index].typ == ItemType.IMAGE:
            self.open_item(index)
            
    def on_file_list_column_clicked(self, *, sort_order: SortOrder):
        self.model.container.sort_order = sort_order
        #Could only fire if sort order changed.
        Publisher.sendMessage('container.changed', container=self.model.container, idx=self.selected_item_index)

    def on_file_list_begin_drag(self, *, obj: Any):
        # Note - this is modifying the input object
        if not self.model.container.virtual_files:
            obj.path = self.model.container.get_item_path(obj.idx)
        else:
            obj.path = None

    def on_container_item_changed(self, *, index: int):
        self.open_item(index)

    def on_favorite_open(self, *, favorite: Favorite, window=None):
        is_placeholder = favorite.page is not None
        try:
            self._open_path(favorite.path, is_placeholder)
            if is_placeholder and favorite.page is not None:
                #Bypass the default page open and manually select the saved index.
                #Otherwise it will try to load the cover page and the selected page.
                #TODO: Would calling open_path on the direct image work better?
                self.select_index(int(favorite.page))
                autodelete = self.model.settings.get('Options', 'PlaceholderDelete') == '1'
                if autodelete:
                    self.model.favorites.remove(favorite.path, is_placeholder)
                    Publisher.sendMessage('favorites.changed', favorites=self.model.favorites, settings=self.model.settings)
                    log.debug(f'Removing placeholder on open: {favorite.path}')
        except FileNotFoundError as e:
            #Favorite invalid; probably deleted manually. Prompt user to remove.
            if _ask_delete_favorite(window, favorite.path) == wx.ID_YES:
                #Duplicate of remove_favorite in main.
                self.model.favorites.remove(favorite.path, is_placeholder)
                Publisher.sendMessage('favorites.changed', favorites=self.model.favorites, settings=self.model.settings)
                Publisher.sendMessage('favorite.opened', favorite=False)

    #This is at least internal to filelist...
    def open_item(self, item_index: int) -> None:
        # --
        # This will need to open _at least_ the specified image.
        # For WebToon, for example, it will:
        # a) Open this image. Get the dimensions
        # b) Canvas realizes this doesn't fill the display (it should also insist on extra padding)...
        # c) Canvas requests the next image as well, repeat until satisfied
        # Additionally, if the dimensions are already (sufficiently) known, this can skip the back and forth and request exactly what's needed.
        # --
        container = self.model.container
        item = container.items[item_index]
        if item.typ == ItemType.IMAGE:
            log.debug(f"fl: requesting load for {item_index}")
            Publisher.sendMessage('canvas.load.img', container=container, item=item, preload=False)
            self._direction = 1 if self._last_opened_item is None or item_index >= self._last_opened_item else -1
            #If cache enabled, additionally send preload requests.
            if meta.CACHE_ENABLED:
                for i in range(meta.PREFETCH_COUNT):
                    idx = item_index + ((i + 1) * self._direction)
                    if 0 < idx < len(container.items) and container.items[idx].typ == ItemType.IMAGE:
                        log.debug(f"fl: requesting cache preload of {idx}")
                        Publisher.sendMessage('canvas.load.img', container=container, item=container.items[idx], preload=True)
                log.debug("fl: done")
            self._last_opened_item = item_index
        else:
            opened = container.open_container(item_index)
            if opened:
                self._set_container(opened)

    def on_file_dropped(self, *, path: Path):
        self.open_path(path)

    def open_parent(self) -> None:
        container = self.model.container
        parent = container.open_parent()
        if parent and parent is not container:
            self._set_container(parent, True)
            self.set_selection(container.path)

    def open_directory(self) -> None:
        #Command handler. Not called by list_ctrl
        class Request():
            start_directory = self.model.container.path
            directory = None
        req = Request()
        # Note - the recipient modifies the Request object
        Publisher.sendMessage('file_list.open_directory_dialog', req=req)
        if req.directory:
            self.open_path(req.directory)
    
    def select_index(self, nindex: int) -> None:
        container = self.model.container
        #Notice that it works even if no item is selected (item = -1)
        if 0 <= nindex < container.item_count:
            self.set_selection(nindex)
            if container.items[nindex].typ == ItemType.IMAGE:
                self.open_item(nindex)

    def on_select_next(self, *, skip: int):
        """Message passing wrapper around select_next"""
        self.select_next(skip)

    def select_next(self, skip: int) -> None:
        nindex = self.selected_item_index + skip
        self.select_index(nindex)

    def select_next_group(self, skip: int) -> None:
        #This should only apply for dual mode. Webtoon will need to do its own thing and not ever call *next.
        #`container.selected_item_index` is the main selection. There may be a "secondary selection", which _should_ always be idx+1
        #if secondary is None, going forward, Request the next item and potentially the one after that.
        #If secondary is not None, going forward, request the item after secondary and potentially the one after that.
        #No sec, backwards: Request the previous item and potentially the one after that.
        #Sec, backwards: Request the previous item and potentially the one after that.
        #    (so backwards is always the same)
        pass

    def open_selected_container(self) -> None:
        #This is called via command, not list_ctrl.
        container = self.model.container
        index = self.selected_item_index
        if container.items[index].typ == ItemType.PARENT:
            self.open_parent()
        elif container.items[index].typ != ItemType.IMAGE:
            container = container.open_container(index)
            self._set_container(container)
            
    def open_sibling(self, skip: int) -> None:
        Publisher.sendMessage('gui.freeze')
        try:
            oldcontainer = self.model.container
            parent = oldcontainer.open_parent()
            if parent and parent is not oldcontainer:
                parentidx = parent.get_item_index(oldcontainer.path)
                assert parentidx != -1, "Parent should contain its child"
                nindex = parentidx + skip
                if 0 <= nindex < parent.item_count and parent.items[nindex].typ != ItemType.PARENT:
                    #Open the parent, then open the next/prev item
                    self._set_container(parent, True)
                    self.set_selection(oldcontainer.path)
                    self.open_item(nindex)
                    if parent.items[nindex].typ == ItemType.IMAGE:
                        self.set_selection(nindex)
        finally:
            Publisher.sendMessage('gui.thaw') 

    def refresh(self) -> None:
        Publisher.sendMessage('cache.flush')
        self.model.container.refresh(self.show_hidden)

    def refresh_after_delete(self, deleted_index: int) -> None:
        container = self.model.container
        self.refresh()
        nindex = deleted_index if self._direction == 1 else deleted_index - 1
        nindex = max(0, min(nindex, len(container.items) - 1))
        self.set_selection(nindex)
        if container.items[nindex].typ == ItemType.IMAGE:
            self.open_item(nindex)

    def on_move_file(self, *, new_dir: Path):
        """ If the opened container is a zipfile, prompt to move it to a new location.
        In theory this could be done for regular dirs too, but this isn't supported.
        """
        if not self._can_move():
            return
        cont = self.model.container
        old_cont = cont
        old_path = cont.path
        filename = old_path.name
        new_path = new_dir / filename
        
        #Basic validation; the UI will check some of these, and `move` should throw if there are other problems
        if (old_path.parent == new_dir):
            raise Exception("The destination and source directories are the same.")
        if not os.path.isdir(new_dir):
            raise Exception(f"The target path '{new_dir}' isn't a directory")
        if os.path.isfile(new_path):
            raise Exception(f"The target path '{new_path}' already exists")
        
        #Preserve
        sort_order = self.model.container.sort_order
        show_hidden = self.model.container.show_hidden
        selection = self.selected_item_index
        cont.close_container()
        self.model.container = None
        
        #On the same physical drive this is nearly instant; across volumes it's potentially hundreds of ms
        #(longer if the drive has to start up or anything else). It's definitely noticable.
        Publisher.sendMessage('busy', busy=True)
        with DebugTimer(f"move: Moving opened archive to '{new_path}'"):
            import shutil
            shutil.move(old_path, new_path)
        Publisher.sendMessage('busy', busy=False)
        
        #Reopen to the old position.
        #I think _open_path could do everything, including the img re-open but I don't trust that block of code.
        cont = CompressedContainer(new_path, sort_order, show_hidden)
        self._set_container(cont, True)
        # This will send an event but it should be harmless.
        self.set_selection(selection)
        
        #The cache is _effectively_ invalidated. This is because a request is the container plus path.
        #Tell the cache to update references to avoid this issue
        Publisher.sendMessage('cache.move_file', old_cont=old_cont, new_cont=cont)
        
    def on_update_move_menu_item(self, event: wx.UpdateUIEvent):
        event.Enable(self._can_move())
    def _can_move(self) -> bool:
        if not self.model.container:
            return False
        return self.model.container.can_move

    def open_path(self, path: Path) -> None:
        #Check if this path is saved as a placeholder. If it is, load it instead
        autoload = self.model.settings.get('Options', 'PlaceholderAutoOpen') == '1'
        if (autoload and self.model.favorites.contains(path, True)):
            favorite = self.model.favorites.getFavorite(path, True)
            self.on_favorite_open(favorite=favorite)
        else:
            self._open_path(path, False)
    def _open_path(self, path: Path, skip_open=False) -> None:
        """Open the given path for viewing. This may be a directory (show images), a single image,
        an archive (e.g. zip) containing images, or a virtual path within a zip archive.
        Opening a single image will open the containing directory and jump directly to that image.
        """
        sort_order = self.model.container.sort_order
        show_hidden = self.model.container.show_hidden
        
        if path.is_dir():
            container = DirectoryContainer(path, sort_order, show_hidden)
            self._set_container(container, skip_open)
        elif path.is_file() and path.suffix.lower() in get_supported_image_extensions():
            container = DirectoryContainer(path.parent, sort_order, show_hidden)
            self._set_container(container, True)
            self.set_selection(path)
            if self.selected_item_index != -1:
                self.open_item(self.selected_item_index)
        elif path.is_file() and path.suffix.lower() in get_supported_container_extensions():
            container = CompressedContainer(path, sort_order, show_hidden)
            self._set_container(container, skip_open)
        else:
            #Attempt to load this as a virtual path
            paths = str(path).split(PATH_SEP)
            root_container_path = Path(paths[0])
            if root_container_path.is_file():
                root_container = CompressedContainer(root_container_path, sort_order, show_hidden)
                container = self._open_virtual_path(root_container, paths[1:])
                if self.selected_item_index == -1:
                    self._set_container(container, skip_open)
                else:
                    self.model.container = container
                    self.open_item(self.selected_item_index)
            else:
                raise FileNotFoundError(_('File or directory does not exist'))

    def set_selection(self, item: int|Path|Item):
        """Modifies the current selection to the given...
        int: Change index to the provided value. Throws if out of range.
        Path: Change selection to the item matching the given path. Does nothing if not found.
        Item: Change selection to the item, if it exists. Does nothing if not found.
        """
        items = self.model.container.items
        old_selected_item = self._selected_item
        if isinstance(item, int):
            if 0 <= item < len(items):
                self._selected_item = items[item]
            else:
                raise RuntimeError("Image index out of bounds")
        elif isinstance(item, Path):
            lst = [i for i in items if i.path.name == item.name]
            if lst:
                self._selected_item = lst[0]
        elif isinstance(item, Item):
            if item in items:
                self._selected_item = item
        else:
            raise RuntimeError("Invalid item set as selected")
        if self._selected_item and self._selected_item != old_selected_item:
            idx = items.index(self._selected_item)
            Publisher.sendMessage('container.selection_changed', idx=idx, item=self._selected_item)

    @property
    def selected_item(self):
        return self._selected_item

    @property
    def selected_item_index(self):
        if self._selected_item is None:
            return -1
        try:
            return self.model.container.items.index(self._selected_item)
        except ValueError:
            return -1

    def toggle_show_hidden(self) -> None:
        self.show_hidden = not self.show_hidden
        self.refresh()
        
    def on_update_hidden_menu_item(self, event: wx.UpdateUIEvent):
        event.Check(self.show_hidden)
        
    def _open_virtual_path(self, container: BaseContainer, paths: list[str]) -> BaseContainer:
        """A virtual path is a path that treats a zip file like a directory, effectively like "file.zip/01.png" (not the actual format).
        Note that this code block is only used to open the virtual container directly, e.g. through a favorite. Navigating through the list_ctrl uses a different code path.
        """
        if not paths:
            return container
        path = Path(paths[0])
        self.set_selection(path)
        item = self._selected_item
        if item is None:
            return container
        else:
            if item.typ == ItemType.IMAGE:
                return container
            else:
                container = container.open_container(self.selected_item_index)
                return self._open_virtual_path(container, paths[1:])

    #TODO: Check calls, see if skip_open can be removed and the caller handle it instead
    def _set_container(self, container: BaseContainer, skip_open=False) -> None:
        if self.model.container is not None:
            self.model.container.close_container()

        #This needs to get all of the image sizes
        # - This shouldn't require a full load, so it should be fast.
        # This does need to be done all at once, for the case of loading a placeholder
        #...or, I guess, in _some_ situations it needs to be done all at once.
        #Otherwise the first page is guaranteed to be its own group
        #and webtoon move just loads things until it doesn't need to load more
        #Either way I need a mechanism to load all at once, and I don't have one.
        #I think it should be here, not container, but how best to communicate with the image loaders?
        #----
        #No. This does not need to be perfect. Honestly it shouldn't try.
        #Page 1 is its own group. After that. _try_ to group as data becomes available.
        #Requesting the next page merely also requests the page after it.
        #Jumping to a specific page should treat that page as the lower page in a group, unless its already known. And proceed from there.
        #Furthermore, I intended to have commands to "shift" the computed layout. For example, if the first image is a credit page,
        #things get out of sync. This should be fixable.
        #Instead of shift, maybe four commands: Mark [lower/upper] page as [single/double]
        #Mark as single would be to fix a credit page throwing things off. Advance to next page. Mark lower as single. Now it displays as one.
        #Mark as double is to fix pages that were manually marked as single, or if the first page _isn't_ supposed to be by itself
        #(I don't know how mags work. I don't know they're _guaranteed_ to put a new chapter as if it was a new book)
        #I'm trying to read some manga and I can't fucking tell. Sigh.
        #Either way, make a basic best guess, then allow the user to fix it.
        #So figure out how those commands should work
        #-----
        #Knowing the full size will be needed for webtoon mode, if I add a "scroll %" widget like I plan to. That will require knowing everything.
        #I need to implement a "get everything, now" load so I can know how long it takes to slurp ~200 images.
        #but I can also do it slowly. Maybe something like:
        #On container load (while in dual/web mode), start loading all images, slowly.
        #If it's ever needed (i.e. on a big page jump), immediately load everything (and block until that's done)
        #Both go through the cache, so ideally this also takes advantage of fully-loaded images when possible.
        #-----
        #Comments on the cache.
        #The cache does not have any kind of delay/slow mechanism. It will process every item in the cache at once.
        #Adding any kind of process would muck things up. Basic explanation:
        #1. Immediately try to get a semaphore. This blocks, because it is initialized at 0, not 1.
        #2. The main thread will make a cache request; this adds to the queue, and the semaphore is released (despite not being acquired - it's not doing things by the book)
        #3. The release() unblocks the cache daemon thread. This processes the requests, all at once.
        #4. When finished, it keeps looping. When it has no items left, it breaks (still in an outer-While-True) and acquires again.
        #5. This _eventually_ blocks - in practice there will be ~3 runs, because 3 files were requested but all were processed at once.
        #--
        #So how to make that not burn through everything at once?
        self.model.container = container
        self._last_opened_item = None

        Publisher.sendMessage('container.opened', container=container)
        Publisher.sendMessage('container.changed', container=container, idx=self.selected_item_index)

        should_open_first = self.model.settings.getint('Options', 'OpenFirst')
        if not skip_open:
            for idx, item in enumerate(self.model.container.items):
                if item.typ == ItemType.IMAGE:
                    if should_open_first and self.selected_item_index == -1:
                        self.set_selection(idx)
                        self.open_item(idx)
                    else:
                        request = ImageCacheLoadRequest(self.model.container, item)
                        log.debug("fl: requesting prefetch of first image in container...")
                        Publisher.sendMessage('cache.load_image', request=request)
                    break
        if should_open_first and self.selected_item_index == -1:
            idx = -1
            if len(self.model.container.items) > 0:
                idx = 0
                if self.model.container.items[0].typ == ItemType.PARENT:
                    if len(self.model.container.items) > 1:
                        idx = 1
            if idx != -1:
                self.set_selection(idx)
        # Get the image sizes for everything at once
        # This is temporary. In practice this should be done only if needed - meaning a sudden jump
        # Instead, it should be trying to load all of these images _slowly_
        size_request = ContainerImageSizeRequest(self.model.container)
        Publisher.sendMessage('cache.get_image_sizes', request=size_request)