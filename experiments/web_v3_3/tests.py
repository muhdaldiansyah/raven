import json,math,os,tempfile,unittest
from unittest.mock import patch
from .mechanisms import decide,IDS,m,select
from .native import RECORD,read_rows

def synthetic():
    # Compare log-softmax output after float32 rounding to the direct delta.
    from ctypes import c_float
    for l,s in [(80,0),(-40,-35),(1,1.000001),(-1e3,1e3),(3,3)]:
        a=decide(IDS,[l,s])
        assert a==decide(IDS[::-1],[s,l])
        assert a["route"]==("LOCAL" if l>s else "SEARCH" if s>l else "INVALID")
        if abs(l-s)<100:
            z=math.log(math.exp(l)+math.exp(s)+1)
            assert abs(c_float(s-z).value-c_float(l-z).value-a["margin"])<=2e-5
        assert math.isclose(sum(a["relative"].values()),1)
    for x in [math.nan,math.inf,-math.inf]:
        assert decide(IDS,[x,0])==dict(route="INVALID")

class Tests(unittest.TestCase):
    def test_math(self):
        synthetic()
        for ids in [(37787,37787),(-1,42106),(248320,37787)]:
            with self.assertRaises(ValueError):
                decide(ids,[0,1])

    def test_records(self):
        with tempfile.TemporaryFile() as f:
            f.write(RECORD.pack(3,248320,7,9,1))
            f.flush()
            self.assertEqual(read_rows(f.fileno(),0,1)[0]["SEARCH"],9)
            with self.assertRaises(ValueError):
                read_rows(f.fileno(),0,2)

    def test_parser(self):
        def raw(tokens):
            return json.dumps(dict(choices=[dict(logprobs=dict(content=[dict(top_logprobs=tokens)]))],
                                   created=1),separators=(',',':')).encode()
        tokens=[dict(id=i,token=t,bytes=list(t.encode()),logprob=-i) for i,t in enumerate(['{"id":1,"token":','LOCAL','SEARCH'])]
        with patch.object(m,'TOP',3),patch.object(m,'IDS',dict(LOCAL=1,SEARCH=2)),patch('experiments.web_v3_3.mechanisms.IDS',(1,2)):
            # Production decision IDs are fixed. Validate selection separately here.
            with patch('experiments.web_v3_3.mechanisms.decide',return_value={}):
                self.assertEqual(select(raw(tokens))[1]["rank"],dict(LOCAL=2,SEARCH=3))
                for bad in [tokens[:-1],tokens+[tokens[1]],tokens[::-1]+[tokens[0]]]:
                    with self.assertRaises(ValueError):
                        select(raw(bad))
