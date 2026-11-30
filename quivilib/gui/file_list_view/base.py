from pathlib import Path

import wx
from pubsub import pub as Publisher
from wx import FileDataObject, DropSource

from quivilib.model.favorites import FavoriteMenuItem


class FileListViewBase(wx.Window):
    def on_context_menu(self, event):
        menu = wx.Menu()
        #Kinda ugly reference to the MainWindow list of favorites...
        fav_list: list[FavoriteMenuItem] = self.Parent.Parent.menu_bar.favorites_menu_items
        for item in fav_list:
            menu.Append(item.ide, item.name)
        #The event handlers were already set by the MainWindow.
        self.PopupMenu(menu)
        menu.Destroy()
        
    def on_begin_drag(self, event: wx.ListEvent):
        sel = self._get_selected_index()
        if sel == -1:
            return
        class Dummy:
            idx = sel
            path: Path | None = None
        obj = Dummy()
        Publisher.sendMessage('file_list.begin_drag', obj=obj)
        if obj.path:
            do = FileDataObject()
            do.AddFile(str(obj.path))
            ds = DropSource(do, self)
            ds.DoDragDrop(wx.Drag_CopyOnly)
            
    def _get_selected_index(self) -> int:
        raise NotImplementedError()
    
    def show(self) -> None:
        raise NotImplementedError()
