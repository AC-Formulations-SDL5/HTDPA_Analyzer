import unittest

import plate_reader_session


class TestRectangularWellBlocks(unittest.TestCase):
    """Gen5 partial reads take one first-to-last well block; reject anything else."""

    def validate(self, wells):
        return plate_reader_session.validate_protocol({"wavelengths": [450], "wells": wells})

    def test_rectangles_and_full_plate_are_accepted(self):
        block = [row + str(col) for row in "ABC" for col in (1, 2, 3)]
        self.assertEqual(self.validate(block)["wells"], block)
        self.assertEqual(self.validate(["E7"])["wells"], ["E7"])
        full = [row + str(col) for row in "ABCDEFGH" for col in range(1, 13)]
        self.assertTrue(self.validate(full)["full_plate"])

    def test_disjoint_or_ragged_selections_are_rejected(self):
        block = [row + str(col) for row in "ABC" for col in (1, 2, 3)]
        for wells in (block + ["E7"], ["A1", "A2", "B1"], ["A1", "H12"]):
            with self.subTest(wells=wells), self.assertRaises(ValueError):
                self.validate(wells)


if __name__ == "__main__":
    unittest.main()
