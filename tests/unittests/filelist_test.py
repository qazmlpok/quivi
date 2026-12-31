import unittest
from pathlib import Path

from quivilib.control.file_list import FileListController
from quivilib.meta import PATH_SEP
from quivilib.model.container import SortOrder, Item
from quivilib.model.container.compressed import CompressedContainer, VirtualCompressedContainer
from quivilib.model.container.directory import DirectoryContainer
from quivilib.model.settings import Settings


class FakeApp():
    def __init__(self):
        #Set in FileListController init. Do not initialize
        self.container = None
        self.settings = Settings('filethatdoesnotexist.ini')
        class FakeFavorites:
            def contains(self, path: Path, is_placeholder=False) -> bool:
                return False
        self.favorites = FakeFavorites()

class Test(unittest.TestCase):
    def setUp(self):
        #file_list relies on having a container so there will be some duplication with the container tests.
        self.zip = CompressedContainer(Path('./tests/dummy.zip'), SortOrder.NAME, False)
        self.zip_names = ['..', 'ateste.zip', 'teste.jpg', 'wteste.gif']

        self.app = FakeApp()
        self.file_list = FileListController(self.app, self.zip)
        #This can't test autoopen without hacking up the settings.
        #Or maybe autoopen should just go away.

    def tearDown(self):
        if self.zip:
            self.zip.close_container()

    def test_select_index(self):
        self.file_list.select_index(1)
        self.assertEqual(self.file_list.selected_item_index, 1)
        self.file_list.select_index(2)
        self.assertEqual(self.file_list.selected_item_index, 2)
        # The zip has a total of 3 real items.
        #select_index does nothing for out of range values. set_selection throws (it has no guard). Should anything clamp the incoming value?
        #self.file_list.select_index(-10)
        #self.assertEqual(self.file_list.selected_item_index, 0)
        #self.file_list.select_index(10)
        #self.assertEqual(self.file_list.selected_item_index, 3)

    def test_set_selection(self):
        #Like select_index but accepts more types of input.
        self.file_list.set_selection(1)
        self.assertEqual(self.file_list.selected_item_index, 1)
        item = self.file_list.selected_item

        self.file_list.set_selection(Path('teste.jpg'))
        self.assertEqual(self.file_list.selected_item_index, 2)

        self.file_list.set_selection(item)
        self.assertEqual(self.file_list.selected_item_index, 1)

        #Invalid item selection will not do anything
        junk = Item(Path('file.jpg'))
        self.file_list.set_selection(junk)
        self.assertEqual(self.file_list.selected_item_index, 1)

        #Invalid path selection will not do anything
        self.file_list.set_selection(Path('file.jpg'))
        self.assertEqual(self.file_list.selected_item_index, 1)

        #Out of bounds int selection will throw
        self.assertRaises(RuntimeError, lambda: self.file_list.set_selection(-1))
        self.assertRaises(RuntimeError, lambda: self.file_list.set_selection(4))

    def test_get_item(self):
        self.file_list.set_selection(1)
        self.assertEqual(self.file_list.selected_item.name, self.zip_names[1])
        self.file_list.set_selection(2)
        self.assertEqual(self.file_list.selected_item.name, self.zip_names[2])
        self.file_list.set_selection(3)
        self.assertEqual(self.file_list.selected_item.name, self.zip_names[3])

    def test_open_parent(self):
        #Modifies state. Closes the zip_file so don't access the container directly
        zipname = self.zip.name
        self.file_list.open_parent()
        #Prevent cleanup from trying to double close
        self.zip = None

        self.assertTrue(isinstance(self.app.container, DirectoryContainer))
        self.assertEqual(self.file_list.selected_item.name, zipname)
        #Name of the directory containing the original zip file
        self.assertEqual(self.app.container.name, 'tests')

    def test_open_selected_container(self):
        zip_path = self.zip.path
        #This is an image - open_selected_container will do nothing
        self.file_list.select_index(2)
        self.file_list.open_selected_container()
        self.assertEqual(self.app.container.path, zip_path)

        #Open ateste.zip. This will close the original container
        self.zip = None
        self.file_list.select_index(1)
        self.file_list.open_selected_container()
        self.assertNotEqual(self.app.container.path, zip_path)
        self.assertTrue(isinstance(self.app.container, VirtualCompressedContainer))

    def test_open_selected_parent(self):
        #Open the parent
        zipname = self.zip.name
        self.file_list.select_index(0)
        self.file_list.open_selected_container()
        #Prevent cleanup from trying to double close
        self.zip = None

        self.assertTrue(isinstance(self.app.container, DirectoryContainer))
        self.assertEqual(self.file_list.selected_item.name, zipname)
        #Name of the directory containing the original zip file
        self.assertEqual(self.app.container.name, 'tests')

    def test_open_path(self):
        #Open path modifies state; don't attempt a double close.
        self.zip = None

        zippath = Path('./tests/dummy.zip')
        dirpath = Path('./tests/dummy')
        imgpath = Path('./tests/dummy/teste.jpg')
        nested = Path(PATH_SEP.join([str(zippath), 'ateste.zip']))

        self.file_list.open_path(dirpath)
        self.assertTrue(isinstance(self.app.container, DirectoryContainer))
        #Selection is undefined without autoopen

        self.file_list.open_path(zippath)
        self.assertTrue(isinstance(self.app.container, CompressedContainer))
        #Selection is undefined without autoopen

        self.file_list.open_path(imgpath)
        self.assertTrue(isinstance(self.app.container, DirectoryContainer))
        self.assertEqual(self.file_list.selected_item.name, 'teste.jpg')

        self.file_list.open_path(nested)
        self.assertTrue(isinstance(self.app.container, VirtualCompressedContainer))
        # Selection is undefined without autoopen
        self.file_list.set_selection(1)
        self.assertEqual(self.file_list.selected_item.name, 'python.png')

    def test_open_sibling(self):
        # Open path modifies state; don't attempt a double close.
        self.zip = None

        zippath = Path('./tests/dummy.zip')
        nested = Path(PATH_SEP.join([str(zippath), 'ateste.zip']))

        self.file_list.open_path(nested)
        self.file_list.open_sibling(1)
        #Default sorted order is zip, jpg, gif.
        self.assertEqual(self.file_list.selected_item.name, 'teste.jpg')

    def test_select_next(self):
        #Values other than 1/-1 should work but are undefined.
        self.file_list.set_selection(1)
        self.assertEqual(self.file_list.selected_item_index, 1)

        self.file_list.select_next(1)
        self.assertEqual(self.file_list.selected_item_index, 2)
        self.file_list.select_next(-1)
        self.assertEqual(self.file_list.selected_item_index, 1)

    def test_select_next_boundary(self):
        self.file_list.set_selection(1)
        self.assertEqual(self.file_list.selected_item_index, 1)

        self.file_list.select_next(-1)
        self.assertEqual(self.file_list.selected_item_index, 0)
        self.file_list.select_next(-1)
        self.assertEqual(self.file_list.selected_item_index, 0)

        #The zip has a total of 3 real items.
        self.file_list.set_selection(3)
        self.assertEqual(self.file_list.selected_item_index, 3)
        self.file_list.select_next(1)
        self.assertEqual(self.file_list.selected_item_index, 3)

    def test_change_sort_order(self):
        #file_list tracks selection by item so changing sort order automatically updates
        #(Do not try last modified)
        self.file_list.set_selection(3)
        self.assertEqual(self.file_list.selected_item.name, 'wteste.gif')
        self.assertEqual(self.file_list.selected_item_index, 3)
        self.zip.sort_order = SortOrder.EXTENSION
        #Order is now 'wteste.gif', 'teste.jpg', 'ateste.zip'
        self.assertEqual(self.file_list.selected_item_index, 1)
        self.zip.sort_order = SortOrder.TYPE
        #Order is now 'teste.jpg', 'wteste.gif', 'ateste.zip'
        self.assertEqual(self.file_list.selected_item_index, 2)
