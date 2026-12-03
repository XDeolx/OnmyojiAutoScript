import unittest
from types import SimpleNamespace as NS
import numpy as np
from test_bondling_stability import load, Timer

class PlateWarningTest(unittest.TestCase):
    def run_case(self, checked=False, text='百物式盘较少，是否继续挑战', responds=True):
        image = np.full((720,1280,3), 60, dtype=np.uint8)
        if checked: image[353:369,553:569] = 220
        calls = []
        def click(rule, **kw):
            calls.append(rule.name)
            if responds: image[353:369,553:569] = 220
        fake = NS(device=NS(image=image), screenshot=lambda: None, click=click)
        fn = load('_handle_low_plate_warning', {'RuleOcr': lambda **kw: NS(
            detect_and_ocr=lambda _: [NS(ocr_text=text)]),
            'RuleClick': lambda **kw: NS(**kw), 'Timer': Timer})
        return fn, fake, calls
    def test_check_before_continue(self):
        fn, fake, calls = self.run_case()
        self.assertTrue(fn(fake))
        self.assertEqual(calls, ['bondling_plate_no_tip','bondling_plate_continue'])
    def test_checked_not_toggled_off(self):
        fn, fake, calls = self.run_case(checked=True)
        self.assertTrue(fn(fake))
        self.assertEqual(calls, ['bondling_plate_continue'])
    def test_other_dialog_not_clicked(self):
        fn, fake, calls = self.run_case(text='式盘不足')
        self.assertFalse(fn(fake))
        self.assertEqual(calls, [])
    def test_unconfirmed_checkbox_never_continues(self):
        fn, fake, calls = self.run_case(responds=False)
        with self.assertRaises(RuntimeError): fn(fake)
        self.assertEqual(calls, ['bondling_plate_no_tip'])
