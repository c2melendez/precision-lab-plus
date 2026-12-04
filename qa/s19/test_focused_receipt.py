import unittest
from focused_receipt import validate
class FocusedReceiptTest(unittest.TestCase):
    def setUp(self):
        self.inv={"a1":"killed","a2":"survived","b1":"not checked"}
    def test_complete(self):
        r=validate(self.inv,["a*"],0)
        self.assertEqual(r["counts"],{"killed":1,"survived":1})
        self.assertEqual(r["authority"],"REVIEW_ONLY_NO_PASS")
    def test_unchecked(self):
        with self.assertRaises(ValueError): validate({"a1":"not checked"},["a*"],0)
    def test_outside(self):
        with self.assertRaises(ValueError): validate({**self.inv,"b1":"killed"},["a*"],0)
    def test_unmatched(self):
        with self.assertRaises(ValueError): validate(self.inv,["z*"],0)
    def test_nonzero(self):
        with self.assertRaises(ValueError): validate(self.inv,["a*"],1)
    def test_duplicate(self):
        with self.assertRaises(ValueError): validate(self.inv,["a*","a*"],0)
