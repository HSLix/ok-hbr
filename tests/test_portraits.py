import unittest

import numpy as np

from battle_plan_tab import portrait_centers


class PortraitTests(unittest.TestCase):
    def test_separate_avatars_with_different_margins_and_titles(self):
        for first, step, top in [(113, 94, 39), (90, 85, 5), (136, 89, 56)]:
            pixels = np.zeros((205, 640), dtype=np.uint8)
            expected = [first + i*step for i in range(6)]
            for x in expected:
                pixels[top:top+62, x-33:x+33] = 160
            self.assertEqual(portrait_centers(pixels), expected)

    def test_connected_glow(self):
        pixels = np.zeros((205, 640), dtype=np.uint8)
        pixels[56:135, 90:630] = 150
        for gap in (0, 4):
            pixels[56:135, 360-gap:360+gap] = 0
            np.testing.assert_allclose(portrait_centers(pixels), np.arange(135, 630, 90), atol=4)
