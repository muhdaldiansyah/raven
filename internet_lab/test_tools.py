import unittest
from types import SimpleNamespace
from internet_lab.tools import *
from internet_lab.interface_eval import fixture_dispatch

def raw(name,args):
    return SimpleNamespace(id="call1",name=name,arguments=args)

class ToolTests(unittest.TestCase):
    def test_schemas(self):
        self.assertEqual([len(schemas(x)) for x in ARMS],[1,2,2,3])
    def test_valid_defaults(self):
        call=validate("two",[raw("web_search",'{"query":"Nimbus"}')])
        self.assertEqual(call.arguments,{"query":"Nimbus","mode":"web","freshness":"any"})
    def test_strict_json(self):
        for args in ('{"query":"a","query":"b"}','{"query":NaN}','{"query":3}',
                     '{"query":"a","extra":1}','{"query":"a","mode":"x"}','{"query":""}'):
            with self.assertRaises(ToolError): validate("two",[raw("web_search",args)])
    def test_multiple_calls_and_unknown_tool(self):
        with self.assertRaises(ToolError): validate("two",[raw("web_search",'{"query":"a"}')]*2)
        with self.assertRaises(ToolError): validate("two",[raw("web_find",'{"source_id":"1","query":"a"}')])
    def test_target_string(self):
        for arg in ('{"target":1}','{"target":"01"}','{"target":"[1]"}','{"target":"file:///tmp/x"}'):
            with self.assertRaises(ToolError): validate("two",[raw("web_fetch",arg)])
    def test_fixture_cache_and_no_egress(self):
        state={"registered":False,"cached":False,"exposed":False}
        self.assertEqual(fixture_dispatch(Call("web_fetch",{"target":"1"}),state)["status"],"unknown_source")
        fixture_dispatch(Call("web_search",{"query":"Nimbus"}),state)
        self.assertFalse(fixture_dispatch(Call("web_fetch",{"target":"1"}),state)["cache_hit"])
        self.assertTrue(fixture_dispatch(Call("web_find",{"source_id":"1","query":"memory"}),state)["cache_hit"])
        self.assertEqual(fixture_dispatch(Call("web_search",{"query":"other"}),state)["status"],"authorization_denied")
