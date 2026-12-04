import unittest
from focused_receipt import validate
class FocusedReceiptTest(unittest.TestCase):
    def setUp(self):
        self.inv={"a1":"killed","a2":"survived","b1":"not checked"}
    def test_complete(self):
        r=validate(self.inv,["a*"],0,self.inv)
        self.assertEqual(r["counts"],{"killed":1,"survived":1})
        self.assertEqual(r["authority"],"REVIEW_ONLY_NO_PASS")
    def test_unchecked(self):
        with self.assertRaises(ValueError): validate({**self.inv,"a1":"not checked"},["a*"],0,self.inv)
    def test_outside(self):
        with self.assertRaises(ValueError): validate({**self.inv,"b1":"killed"},["a*"],0,self.inv)
    def test_unmatched(self):
        with self.assertRaises(ValueError): validate(self.inv,["z*"],0,self.inv)
    def test_nonzero(self):
        with self.assertRaises(ValueError): validate(self.inv,["a*"],1,self.inv)
    def test_duplicate(self):
        with self.assertRaises(ValueError): validate(self.inv,["a*","a*"],0,self.inv)
    def test_omitted_killed(self):
        with self.assertRaisesRegex(ValueError,"incomplete or foreign inventory"): validate({"a2":"survived","b1":"not checked"},["a*"],0,self.inv)
    def test_foreign(self):
        with self.assertRaises(ValueError): validate({**self.inv,"c1":"not checked"},["a*"],0,self.inv)
