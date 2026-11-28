import os
import sys
import unittest
from pathlib import Path

from quivilib.i18n import _
from quivilib.model.container import SortOrder, ItemType
from quivilib.model.container.directory import DirectoryContainer
from quivilib.model.container.root import RootContainer


@unittest.skipUnless(sys.platform.startswith("win"), "requires Windows")
class Test(unittest.TestCase):
    def setUp(self):
        self.dir = RootContainer(SortOrder.TYPE, False)

    def test_refresh(self):
        old_count = self.dir.item_count

        self.dir.refresh(False)

        self.assertEqual(old_count, self.dir.item_count)

    def test_sort_order_name(self):
        self.dir.sort_order = SortOrder.NAME

    def test_sort_order_ext(self):
        self.dir.sort_order = SortOrder.EXTENSION

    def test_sort_order_type(self):
        self.dir.sort_order = SortOrder.TYPE

    def test_name(self):
        self.assertEqual(self.dir.name, _('My Computer'))

    def test_item_count(self):
        self.assertGreater(self.dir.item_count, 0)

    def test_open_parent(self):
        parent = self.dir.open_parent()
        self.assertTrue(parent is self.dir)

    def test_open_child(self):
        # Opening a directory gives a directory whose parent is the RootContainer
        cwd = Path(os.getcwd())
        for i in range(len(self.dir.items)):
            if self.dir.items[i].typ == ItemType.DIRECTORY and self.dir.items[i].path.drive == cwd.drive:
                subdir = self.dir.open_container(i)
                parent = subdir.open_parent()
                self.assertTrue(isinstance(parent, RootContainer))
                self.assertTrue(isinstance(subdir, DirectoryContainer))
                return
        self.fail("Can't find drive?")

    def test_get_item_name(self):
        self.dir.sort_order = SortOrder.EXTENSION
        lst = [self.dir.get_item_name(i) for i in range(self.dir.item_count)]

    def test_get_item_extension(self):
        self.dir.sort_order = SortOrder.EXTENSION
        lst = [self.dir.get_item_extension(i) for i in range(self.dir.item_count)]

    def test_path(self):
        self.assertEqual(self.dir.path, Path('/'))
