import unittest
from types import SimpleNamespace
from unittest.mock import patch
from zipfile import ZipFile

import cv2
import numpy as np

import battle_gallery
import battle_unit
from battle_plan import _v2_ids


class UnitTest(unittest.TestCase):
    def setUp(self):
        self.frame = cv2.imdecode(np.frombuffer(battle_unit.EXAMPLE.read_bytes(), np.uint8), 1)

    def test_bundled_ids(self):
        with ZipFile(battle_gallery.BUNDLED) as archive:
            styles = [n.split("/")[0] for n in archive.namelist() if n.endswith(".webp")]
        self.assertEqual(styles.count("31A:Karen_Asakura:009"), 2)
        self.assertTrue(set(styles).issubset(_v2_ids()))

    def test_team(self):
        with patch.object(battle_gallery, "UPDATED", battle_gallery.BUNDLED):
            battle_gallery.gallery.cache_clear()
            self.addCleanup(battle_gallery.gallery.cache_clear)
            for shape in [(1920, 1080), (1280, 720)]:
                frame = cv2.resize(self.frame, shape, interpolation=cv2.INTER_AREA)
                slots = battle_unit.read_unit(frame)
                self.assertEqual([s["styleId"] for s in slots], [
                    "31D:Fubuki_Mikoto:003", "31E:Ichiko_Ohshima:006", "31A:Karen_Asakura:009",
                    "31F:Mion_Yanagi:006", "31C:Yayoi_Bungo:006", "31C:Ivar_Bon_Yamawaki:008"])
                self.assertEqual([s["support"]["styleId"] for s in slots], [
                    "31A:Tama_Kunimi:009", "31C:Yayoi_Bungo:004", "31X:Yingxia_Li:007",
                    "31F:Mion_Yanagi:005", "31X:Vritika_Balakrishnan:005", "31X:Charlotta_Skopovskaya:005"])
                self.assertEqual([s["rank"] for s in slots], [2, 4, 1, 1, 4, 4])
                self.assertEqual([s["reincarnation"] for s in slots], [1, 1, 10, 1, 20, 5])
                self.assertEqual([s["flower"] for s in slots], [False, False, True, False, True, False])
                self.assertEqual([s["support"]["rank"] for s in slots], [3, 1, 2, 0, 1, 2])

    def test_missing_support_and_incomplete_team(self):
        self.frame[740:900, 130:380] = 0
        with patch.object(battle_unit, "closest", return_value="style"):
            slots = battle_unit.read_unit(self.frame)
            self.assertIsNone(slots[0]["support"])
            self.assertIsNotNone(slots[1]["support"])
        self.frame[600:700, :380] = 0
        with self.assertRaisesRegex(ValueError, "完整"):
            battle_unit.read_unit(self.frame)

    def test_wrong_screen(self):
        with self.assertRaisesRegex(ValueError, "队伍"):
            battle_unit.read_unit(np.zeros_like(self.frame))
        with self.assertRaisesRegex(ValueError, "16:9"):
            battle_unit.read_unit(self.frame[:700])
        with self.assertRaisesRegex(RuntimeError, "截图"):
            battle_unit.capture_unit(SimpleNamespace(method=None))
