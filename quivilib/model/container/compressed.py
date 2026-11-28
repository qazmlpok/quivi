import io
import os
import sys
from datetime import datetime
from pathlib import Path
from typing import Protocol, IO, Sequence
from zipfile import ZipFile as PyZipFile, ZipInfo

from pubsub import pub as Publisher

from quivilib import tempdir
from quivilib.meta import PATH_SEP
from quivilib.model.container import Item, ItemType, SortOrder
from quivilib.model.container.base import BaseContainer
from quivilib.model.container.directory import DirectoryContainer


class CompressedFileFormat(Protocol):
    def __init__(self, path: Path) -> None:
        pass
    @staticmethod
    def is_valid_extension(ext: str) -> bool:
        pass
    def list_files(self) -> list[tuple[Path, datetime]]:
        pass
    def open_file(self, path: Path) -> IO[bytes]:
        pass
    def close(self) -> None:
        pass

def _copy_files(f_read, f_write):
    f_write.write(f_read.read())

def _is_hidden(path: Path) -> bool:
    if sys.platform != 'win32' and path.name.startswith('.'):
        return True
    return False


class ZipFile(CompressedFileFormat):
    #TODO: (3,4) Improve: how to deal with password protected files?
    
    def __init__(self, path: Path) -> None:
        super().__init__(path)
        self.path = path
        self.file = PyZipFile(path, 'r')
        self.mapping = {}
        for f in self.file.infolist():
            self.mapping[Path(f.filename)] = f
        
    @staticmethod
    def is_valid_extension(ext: str) -> bool:
        return ext.lower() in ['.zip', '.cbz']

    def is_solid(self):
        #zip does not support solid archives
        return False
    
    def list_files(self) -> list[tuple[Path, datetime]]:
        return [(path, datetime(*info.date_time))
                for path,info in self.mapping.items()
                if not info.is_dir()]
        
    def open_file(self, path: Path) -> IO[bytes]:
        encpath: str|ZipInfo
        if path in self.mapping:
            encpath = self.mapping[path]
        else:
            encpath = str(path)
        # This could return a filehandle instead of slurping bytes. This appears to have no benefit in the general case.
        #return self.file.open(encpath)
        return io.BytesIO(self.file.read(encpath))

    def close(self) -> None:
        self.file.close()
        self.file = None    # type: ignore[assignment]


class RarFileExternal(CompressedFileFormat):
    @staticmethod
    def is_valid_extension(ext: str) -> bool:
        return ext.lower() in ['.rar', '.cbr']

    def __init__(self, path: Path) -> None:
        super().__init__(path)
        #Import here to delay creation of the temp dir until it's needed.
        import rarfile
        rarfile.HACK_TMP_DIR = tempdir.get_temp_dir()
        from rarfile import RarFile as PyRarFile
        self.path = path
        self.file = PyRarFile(path, 'r')
        #Force an exception if the file is invalid
        self.list_files()

    def is_solid(self):
        return self.file.is_solid()
    
    def list_files(self):
        return [(Path(f.filename), datetime(*f.date_time))
                for f in self.file.infolist() 
                if f.filename[-1] not in '\\/']
        
    def open_file(self, path: Path) -> IO[bytes]:
        #This could return a filehandle instead of slurping bytes (do not do this on a solid archive). This appears to have no benefit in the general case.
        #return self.file.open(self.conv_path(path))
        return io.BytesIO(self.file.read(self.conv_path(path)))

    def close(self) -> None:
        self.file.close()
        self.file = None    # type: ignore[assignment]

    def conv_path(self, path: Path) -> str:
        npath = str(path)
        #rarfile doesn't like Windows backslashes
        #Anything else? There's a " 0" file, for example. Might be ".."
        return npath.replace(os.sep, '/')


class CompressedContainer(BaseContainer):
    def __init__(self, path: Path, sort_order: SortOrder, show_hidden: bool) -> None:
        self._path = path.resolve()
        classes: list[type[CompressedFileFormat]]
        if ZipFile.is_valid_extension(self._path.suffix):
            classes = [ZipFile, RarFileExternal]
        elif RarFileExternal.is_valid_extension(self._path.suffix):
            classes = [RarFileExternal, ZipFile]
        else:
            assert False, 'Invalid compressed file extension'
        firstExcep: Exception|None = None
        archive: CompressedFileFormat|None = None
        for zipclass in classes:
            try:
                _archive = zipclass(self._path)
                #this will force an exception if it's not the right type of file
                _archive.list_files()
                archive = _archive
                break
            except Exception as e:
                if firstExcep is None:
                    firstExcep = e
        if archive is None:
            #Report the first error raised (e.g. "Not a zip file"), not the last.
            raise firstExcep
        self.file: CompressedFileFormat = archive

        super().__init__(sort_order, show_hidden)
        Publisher.sendMessage('container.opened', container=self)

    def _list_paths(self) -> Sequence[tuple[Path, datetime|None]]:
        paths: list[tuple[Path, datetime|None]] = []
        for path, last_modified in self.file.list_files():
            if not self.show_hidden and _is_hidden(path):
                continue
            paths.append((path, last_modified))
        paths.insert(0, (Path('..'), None))
        return paths
        
    def close_container(self) -> None:
        if self.file is not None:
            self.file.close()

    @property
    def can_move(self) -> bool:
        return True
    
    @property
    def name(self):
        return self._path.name

    def open_parent(self) -> BaseContainer:
        parent = DirectoryContainer(self._path.parent, self._sort_order, self.show_hidden)
        return parent
    
    def open_container(self, item_index: int) -> BaseContainer:
        """Open a new container from this container's contents.
        Zipfiles within zipfiles are special and have a dedicated container type.
        """
        item = self.items[item_index]
        if item.typ == ItemType.COMPRESSED:
            temp_file = self._save_container(item)
            return VirtualCompressedContainer(temp_file, item.name, [], [], self._path, self._sort_order, self.show_hidden)
        else:
            return super().open_container(item_index)
    
    def open_image(self, item_index: int) -> IO[bytes]:
        path = self.items[item_index].path
        img = self.file.open_file(path)
        return img 
    
    @property
    def virtual_files(self):
        return True
    
    @staticmethod
    def is_valid_extension(ext: str) -> bool:
        return ZipFile.is_valid_extension(ext) or RarFileExternal.is_valid_extension(ext)
    
    @property
    def path(self) -> Path:
        return self._path
    
    @property
    def universal_path(self) -> Path|None:
        return self.path
    
    def can_delete_contents(self, index: int) -> bool:
        return False
    def can_delete_self(self) -> bool:
        return True

    def delete_self(self, window) -> None:
        BaseContainer._delete_file(self._path, window)

    def get_item_path(self, item_index: int) -> Path:
        if item_index == 0:
            return super().get_item_path(item_index)
        return self.path / self.items[item_index].path
    
    def get_item_name(self, item_index: int) -> str:
        return str(self.items[item_index].path)
        
    def _save_container(self, item: Item) -> Path:
        """Save a container inside this container as a temp file.
        
        @param item: item of the container
        @return: temp file path
        """
        ext = item.suffix
        in_file = self.file.open_file(item.path)
        #Must change whenever passwords are supported
        with tempdir.get_temp_file(ext=ext) as out_file:
            _copy_files(in_file, out_file)
            temp_file = out_file.name
        return Path(temp_file)


class VirtualCompressedContainer(CompressedContainer):
    def __init__(self, path: Path, name: str, parent_names: list[str], parent_paths: list[Path], original_container_path: Path, sort_order: SortOrder, show_hidden: bool) -> None:
        """Create a VirtualCompressedContainer (a compressed file inside another
        compressed file).
        
        @param path: physical path of the file (will be a in a temp dir with a random name)
        @param name: file name of the container (as originally inside the parent)
        @param parent_names: names of parent containers
        @param parent_paths: physical paths of parent containers
        @param original_container_path: path of the first 'real' ancestor of the container
            (the first which is not in a temp dir)
        """
        self._name = name
        self.parent_names = parent_names
        self.parent_paths = parent_paths
        self.original_container_path = original_container_path
        self.parent_path = self.original_container_path
        for parent_name in self.parent_names:
            self.parent_path /= parent_name
        #: container_path contains the 'virtual' path of the container
        #: (e.g. C:/foo.zip/bar.rar/foobar.zip)
        self.container_path = self.parent_path / self._name
        self._universal_path = Path(PATH_SEP.join([str(self.original_container_path)] +
                                       self.parent_names + [self._name]))
        CompressedContainer.__init__(self, path, sort_order, show_hidden)
        
    def open_container(self, item_index: int) -> BaseContainer:
        item = self.items[item_index]
        if item.typ == ItemType.COMPRESSED:
            temp_file = self._save_container(item)
            parent_names = self.parent_names[:]
            parent_names.append(self.name)
            parent_paths = self.parent_paths[:]
            parent_paths.append(self._path)
            return VirtualCompressedContainer(temp_file, item.name, parent_names,
                                              parent_paths, self.original_container_path,
                                              self._sort_order, self.show_hidden)
        else:
            return BaseContainer.open_container(self, item_index)
        
    def open_parent(self) -> BaseContainer:
        parent = None
        if len(self.parent_names) == 0:
            parent = CompressedContainer(self.original_container_path, self.sort_order, self.show_hidden)
        else:
            parent_names = self.parent_names[:]
            parent_name = parent_names.pop()
            parent_paths = self.parent_paths[:]
            parent_path = parent_paths.pop()
            parent = VirtualCompressedContainer(parent_path, parent_name, parent_names,
                                                parent_paths, self.original_container_path,
                                                self._sort_order, self.show_hidden)
        #TODO: (2,2) Test: test if this works
        #Works on single-level archives, at least.
        parent.selected_item = self.path
        return parent

    @property
    def can_move(self) -> bool:
        #Doesn't make sense for a nested container.
        return False

    @property
    def path(self) -> Path:
        return self.container_path
    
    @property
    def name(self):
        return self._name
    
    def can_delete_contents(self, index: int) -> bool:
        return False
    def can_delete_self(self) -> bool:
        return False
    
    @property
    def universal_path(self) -> Path|None:
        return self._universal_path
    
    def get_item_path(self, item_index: int) -> Path:
        if item_index == 0:
            return CompressedContainer.get_item_path(self, item_index)
        return self.container_path / self.items[item_index].path
