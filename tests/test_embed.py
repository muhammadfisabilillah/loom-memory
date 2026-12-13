import math
import unittest

from loom.embed import DIM, embed


class EmbedTest(unittest.TestCase):
    def test_dimensions(self):
        self.assertEqual(len(embed("hello world")), DIM)

    def test_l2_normalised(self):
        vector = embed("the web server lives in app/main.py")
        self.assertAlmostEqual(math.sqrt(sum(c * c for c in vector)), 1.0, places=6)

    def test_deterministic(self):
        self.assertEqual(embed("same text"), embed("same text"))

    def test_empty_text_is_zero_vector(self):
        # No grams -> no signal: a zero vector of the right length.
        vector = embed("")
        self.assertEqual(len(vector), DIM)
        self.assertEqual(vector, [0.0] * DIM)


if __name__ == "__main__":
    unittest.main()
