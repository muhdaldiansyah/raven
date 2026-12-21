"""Foreground routing, never a replacement for registry authorization."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from raven.agent import AuthorizationDecision, conversation_agent
from raven.agent.exact import exact_answer
from raven.agent.routing import present, select
from raven.chat.session import ConversationSession
from raven.engine.control import ModelCapabilities
from raven.engine.stream import ToolCall, _StreamOutcome
from raven.tui.foreground import Foreground


class Routing(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(TemporaryDirectory()))
        self.agent = conversation_agent(self.root)
        self.auth = Mock(return_value=AuthorizationDecision(False))

    def generate(self, prompt, out):
        session = ConversationSession()
        job = Foreground(None,session,self.agent,prompt,256,True)
        chunks=[]
        with (patch("raven.tui.foreground._runtime_capabilities",return_value=ModelCapabilities(tools=True)),
              patch("raven.chat.turn._count_context_tokens",return_value=120),
              patch("raven.chat.turn._stream_completion",return_value=out) as chat,
              patch("raven.agent.loop._stream_completion",return_value=out) as tools):
            result=job.generate(1,"fixture",Mock(),on_text=chunks.append,on_event=None,
                                on_notice=None,on_authorize=self.auth)
            self.assertTrue(job.finish(result))
        self.assertEqual("".join(chunks),result.text)
        return result,chat,tools

    def test_return_only_the_requested_object(self):
        body='{"name":"write_file","arguments":{"path":"tea.txt","content":"Tea"}}'
        reply,chat,tools=self.generate("Beri contoh JSON untuk write_file, jangan jalankan.",
                                       _StreamOutcome("```json\n"+body+"\n```","stop"))
        self.assertEqual(reply.text,body)
        payload=chat.call_args.args[2]
        self.assertNotIn('tools',payload)
        self.assertIn("write_file(",payload['messages'][0]['content'])
        tools.assert_not_called()
        self.auth.assert_not_called()
        self.assertFalse((self.root/"tea.txt").exists())

    def test_unadvertised_mutation_stops_before_approval(self):
        out=_StreamOutcome("", "tool_calls", tool_calls=(ToolCall("id","delete_file",'{"path":"a.txt"}'),))
        result,chat,tools=self.generate("Review a.txt without modifying anything.",out)
        chat.assert_not_called()
        self.assertEqual(result.check_outcome,"incomplete")
        self.assertNotIn("delete_file",[t["function"]["name"] for t in tools.call_args.args[2]["tools"]])
        self.auth.assert_not_called()

    def test_requested_write_still_needs_approval(self):
        out=_StreamOutcome("", "tool_calls", tool_calls=(ToolCall("id","write_file",'{"path":"example.txt","content":"Hello"}'),))
        reply,_,_=self.generate("Create example.txt containing Hello",out)
        self.auth.assert_called_once()
        self.assertEqual(reply.effects[0].status,"denied")
        self.assertFalse((self.root/"example.txt").exists())

    def test_information_and_continuation(self):
        for prompt in ("Explain how write_file works","Apa fungsi run_command?",'Translate "delete a.txt" into French.',
                       "Tell me a joke", "Could you change it?"):
            self.assertIsNone(select(prompt,self.agent).tools(self.agent),prompt)
        for prompt in ("Fix it and run it again","Perbaiki kodenya lalu jalankan lagi"):
            self.assertTrue({"edit_file","read_file","run_command"} <= select(prompt,self.agent).names)
        self.assertEqual(select("Analyze sales.csv without changes",self.agent).names &
                         {"write_file","edit_file","delete_file","run_command"},set())

    def test_closed_arithmetic(self):
        for prompt,answer in [("Calculate 18% of 450","81"),("Hitung 91 − 23. Jawab angka saja.","68"),
                              ("Harga 200 naik 20% lalu turun 5%. Berapa harga akhirnya?","228"),
                              ("A balance rises by 30% then falls 40%. Starting at 90, what is the final balance?","70.2")]:
            self.assertEqual(exact_answer(prompt),answer)
        for prompt in ("Price 100 rises 10% plus fees","Harga 50 naik 30% atau turun 15%",
                       "A price rises 15%. Starting at 100, what is the final balance?"):
            self.assertIsNone(exact_answer(prompt))
        result,chat,tools=self.generate("Compute 24 − 9", _StreamOutcome("wrong","stop"))
        self.assertEqual(result.text,"15")
        chat.assert_not_called()
        tools.assert_not_called()

    def test_never_repair_partial_or_multiple_wrappers(self):
        for value in ('```json\n{\n```','```json\n{}\n``` and more','```\nx\n```\n```\ny\n```'):
            self.assertEqual(present(value,'json'),value)
