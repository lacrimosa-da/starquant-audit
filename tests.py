from pathlib import Path
from dataclasses import replace
from datetime import datetime
from decimal import Decimal as D
import unittest
from starquant_audit import *

class AuditTests(unittest.TestCase):
    def setUp(self):
        self.fills=read_fills(Path(__file__).parent/'examples/fills.csv')
    def test_valid(self):
        r=audit(self.fills,10000,expected_nav='9994')
        self.assertTrue(r['pass']); self.assertEqual(D(r['ending_nav']),D('9994'))
        self.assertEqual(D(r['fees']),D('6'))
    def assert_code(self, fills, code, **kwargs):
        r=audit(fills,10000,**kwargs)
        self.assertFalse(r['pass']); self.assertIn(code,[i['code'] for i in r['issues']])
    def test_future_feature(self):
        a=self.fills[0]; self.assert_code([replace(a,input_at=a.fill_at)],'TIME')
    def test_fill_at_signal(self):
        a=self.fills[0]; self.assert_code([replace(a,fill_at=a.signal_at)],'TIME')
    def test_cash_reconciliation(self):
        a=self.fills[0]; self.assert_code([replace(a,cash_after=D('9000'))],'CASH_RECON')
    def test_negative_cash(self):
        a=self.fills[0]; self.assert_code([replace(a,price=D('200'))],'CASH')
    def test_sell_without_holding(self):
        self.assert_code([self.fills[2]],'HOLDING')
    def test_same_day_sale(self):
        a,b=self.fills[0],self.fills[2]
        self.assert_code([a,replace(b,signal_at=datetime(2020,1,2,11,0),input_at=datetime(2020,1,2,10,59),fill_at=datetime(2020,1,2,11,1),cash_after=D('10048'))],'T+1')
    def test_position_limit(self):
        self.assert_code(self.fills[:2],'POSITION_LIMIT',max_positions=1)
    def test_duplicate(self):
        self.assert_code([self.fills[0]]*2,'ID')
    def test_out_of_order(self):
        self.assert_code([self.fills[1],self.fills[0]],'ORDER')
    def test_marked_nav(self):
        self.assertTrue(audit(self.fills[:1],10000,final_marks={'DEMO_A':'10.10'},expected_nav='10009')['pass'])
        self.assert_code(self.fills[:1],'MARK',final_marks={})
    def test_fake_nav(self):
        self.assert_code(self.fills,'NAV_RECON',expected_nav='10000')
    def test_lot(self):
        self.assert_code([replace(self.fills[0],quantity=99)],'LOT')
    def test_bootstrap_constant(self):
        r=paired_block_bootstrap([0]*10,[.001]*10,block=3)
        self.assertAlmostEqual(r['mean_delta_bp'],10)
        self.assertAlmostEqual(r['lower95_bp'],10)
        self.assertAlmostEqual(r['upper95_bp'],10)
    def test_bootstrap_rejects_bad_series(self):
        with self.assertRaises(ValueError):
            paired_block_bootstrap([0,1],[0],block=1)
    def test_stress(self):
        self.assertEqual(fixed_path_stress(self.fills,'.01'),D('4'))

if __name__=='__main__':
    unittest.main()
