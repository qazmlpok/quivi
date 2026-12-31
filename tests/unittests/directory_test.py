import unittest
from pathlib import Path

from quivilib.model.container import SortOrder
from quivilib.model.container.compressed import CompressedContainer
from quivilib.model.container.directory import DirectoryContainer


class Test(unittest.TestCase):
    def setUp(self):
        self.dir = DirectoryContainer(Path('./tests/dummy'), SortOrder.TYPE, False)

    def test_refresh(self):
        old_count = self.dir.item_count

        self.dir.refresh(False)

        self.assertEqual(old_count, self.dir.item_count)

    def test_sort_order_name(self):
        self.dir.sort_order = SortOrder.NAME
        lst = [item.name for item in self.dir.items]
        self.assertEqual(lst, ['..', 'ateste.zip', 'dir', 'teste.jpg', 'wteste.gif'])

    def test_sort_order_ext(self):
        self.dir.sort_order = SortOrder.EXTENSION
        lst = [item.name for item in self.dir.items]
        self.assertEqual(lst, ['..', 'dir', 'wteste.gif', 'teste.jpg', 'ateste.zip'])

    def test_sort_order_type(self):
        self.dir.sort_order = SortOrder.TYPE
        lst = [item.name for item in self.dir.items]
        self.assertEqual(lst, ['..', 'dir', 'teste.jpg', 'wteste.gif', 'ateste.zip'])

    def test_sort_numbers(self):
        self.dir = DirectoryContainer(Path('./tests/Order'), SortOrder.NAME, False)
        self.dir.sort_order = SortOrder.NAME
        lst = [item.name for item in self.dir.items]
        self.assertEqual(lst, ['..',
                '1.png', '1a.png', '2.png', '2a.png', '8.png', '8a.png', '9.png', '9a.png',
                '10.png', '10a.png', '11.png', '11a.png', 'a9.png', 'a10.png', 'a11.png',
        ])

    def test_sort_numbers_nested(self):
        #This needs to use a zip file because a dir container won't include sub-files
        self.dir = CompressedContainer(Path('./tests/Order_nested.zip'), SortOrder.NAME, False)
        self.dir.sort_order = SortOrder.NAME
        lst = [item.path for item in self.dir.items]
        #Use a Path object to avoid \ / issues.
        fnames = ['1.png', '2.png', '8.png', '9.png', '10.png', '11.png']
        dirs = ['c1', 'c2']
        paths = [Path('..')]
        for dname in dirs:
            for fname in fnames:
                paths.append(Path(dname) / fname)
        self.assertEqual(lst, paths)

    def test_name(self):
        self.assertEqual(self.dir.name, 'dummy')

    def test_item_count(self):
        self.assertEqual(self.dir.item_count, 5)

    def test_open_parent(self):
        parent = self.dir.open_parent()
        self.assertEqual(parent.path, self.dir.path.parent)

    def test_get_item_name(self):
        self.dir.sort_order = SortOrder.EXTENSION
        lst = [self.dir.get_item_name(i) for i in range(self.dir.item_count)]
        self.assertEqual(lst, ['..', 'dir', 'wteste.gif', 'teste.jpg', 'ateste.zip'])

    def test_get_item_extension(self):
        self.dir.sort_order = SortOrder.EXTENSION
        lst = [self.dir.get_item_extension(i) for i in range(self.dir.item_count)]
        self.assertEqual(lst, ['', '', 'gif', 'jpg', 'zip'])
