import unittest
from pathlib import Path

from quivilib.model.container import SortOrder
from quivilib.model.container.compressed import CompressedContainer


class Test(unittest.TestCase):
    def setUp(self):
        self.zip = CompressedContainer(Path('./tests/dummy.zip'), SortOrder.TYPE, False)
        self.rar = CompressedContainer(Path('./tests/dummy.rar'), SortOrder.TYPE, False)

    def tearDown(self):
        if self.zip:
            self.zip.close_container()
        if self.rar:
            self.rar.close_container()

    def test_refresh_zip(self):
        old_count = self.zip.item_count

        self.zip.refresh(False)

        self.assertEqual(old_count, self.zip.item_count)

    def test_refresh_rar(self):
        old_count = self.rar.item_count

        self.rar.refresh(False)

        self.assertEqual(old_count, self.rar.item_count)

    def test_sort_order_name(self):
        self.zip.sort_order = SortOrder.NAME
        lst = [item.name for item in self.zip.items]
        self.assertEqual(lst, ['..', 'ateste.zip', 'teste.jpg', 'wteste.gif'])

    def test_sort_order_ext(self):
        self.zip.sort_order = SortOrder.EXTENSION
        lst = [item.name for item in self.zip.items]
        self.assertEqual(lst, ['..', 'wteste.gif', 'teste.jpg', 'ateste.zip'])

    def test_sort_order_type(self):
        self.zip.sort_order = SortOrder.TYPE
        lst = [item.name for item in self.zip.items]
        self.assertEqual(lst, ['..', 'teste.jpg', 'wteste.gif', 'ateste.zip'])

    def test_name(self):
        self.assertEqual(self.zip.name, 'dummy.zip')
        
    def test_item_count(self):
        self.assertEqual(self.zip.item_count, 4)
        
    def test_open_parent(self):
        parent = self.zip.open_parent()
        self.assertEqual(parent.path, self.zip.path.parent)
        
    def test_get_item_name(self):
        self.zip.sort_order = SortOrder.EXTENSION
        lst = [self.zip.get_item_name(i) for i in range(self.zip.item_count)]
        filepaths = ['..', 'dummy/wteste.gif', 'dummy/teste.jpg', 'dummy/ateste.zip']
        normalized = [str(Path(x)) for x in filepaths]
        self.assertEqual(lst, normalized)

    def test_get_item_extension(self):
        self.zip.sort_order = SortOrder.EXTENSION
        lst = [self.zip.get_item_extension(i) for i in range(self.zip.item_count)]
        self.assertEqual(lst, ['', 'gif', 'jpg', 'zip'])

    def test_open_image_zip(self):
        self.zip.sort_order = SortOrder.TYPE
        self.assertEqual(self.zip.items[2].name, 'wteste.gif')
        img = self.zip.open_image(2).read()
        with open('./tests/dummy/wteste.gif', 'rb') as imgfile:
            img_ref = imgfile.read()
        self.assertNotEqual(img, b'')
        self.assertEqual(img, img_ref)

    def test_open_image_rar(self):
        self.rar.sort_order = SortOrder.TYPE
        self.assertEqual(self.rar.items[2].name, 'wteste.gif')
        img = self.rar.open_image(2).read()
        with open('./tests/dummy/wteste.gif', 'rb') as imgfile:
            img_ref = imgfile.read()
        self.assertNotEqual(img, b'')
        self.assertEqual(img, img_ref)

    def test_unicode_zip(self):
        unicode_zip = CompressedContainer(Path('./tests/Unicode.zip'), SortOrder.TYPE, False)
        lst = [unicode_zip.get_item_name(i) for i in range(unicode_zip.item_count)]
        lst.sort()
        #Mix of Japanese, Korean, and Chinese - this would cause problems without full Unicode support
        #since no other single codepage accounts for all.
        filepaths = ['..', 'English/カタカナ.png', 'English/한글.png', 'English/汉字.png', 'English/内部/한글.png', 'English/内部/汉字.png']
        normalized = [str(Path(x)) for x in filepaths]
        normalized.sort()
        self.assertEqual(lst, normalized)
