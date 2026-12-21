"""Bounded output and completion paths through the production turn."""
from unittest import TestCase
from unittest.mock import patch

from raven.agent import run_agent_turn
from raven.agent.exact import exact_answer


class Outputs(TestCase):
    def test_exact(self):
        for prompt, expected in [
            ('Return the exact string "007.K!"', "007.K!"),
            ('Salin persis "3 + 4".', "3 + 4"),
            ("Salin versi v8.03.0 tanpa tambahan apa pun.", "v8.03.0"),
            ("Integer only: evaluate 8 * (5 - 9).", "-32"),
            ("Compute 55 / 5. Integer only.", "11"),
            ("Hitung 4 dibagi 5. Dua desimal.", "0,80"),
            ("Jika penyebut nol jawab TIDAK SAH. Berapa 7 dibagi 0?", "TIDAK SAH"),
            ("If undefined reply VOID. Compute 1 / 0.", "VOID"),
        ]:
            with self.subTest(prompt=prompt):
                self.assertEqual(exact_answer(prompt), expected)

    def test_decline(self):
        for text in ('Explain "copy exactly 12".', 'Compute 7 / 2. Integer only.',
                     'Calculate 3 + 4. Percentage only.', 'Translate "Hitung 9 + 2".',
                     'Write 900 to file.txt.', 'Return "42" and explain.', "4/5/2021"):
            self.assertIsNone(exact_answer(text), text)

    def test_chat_streaming(self):
        callback = [].append
        with patch("raven.agent.loop.stream_chat") as chat:
            run_agent_turn(1, "local", "Hello!", on_text=callback)
            self.assertIs(chat.call_args.kwargs["on_text"], callback)
            chat.assert_called_once()


class Completion(TestCase):
    def setUp(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from raven.agent import build_agent_session
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.agent = build_agent_session(self.root)
        self.src = self.root / "data.txt"
        self.src.write_text("uid: 007.A\nuid2=80\n")
        self.dest = self.root / "id.txt"
        self.approvals = []

    def turn(self, prompt, *, approve=True, before=None, **kwargs):
        from raven.agent import AuthorizationDecision

        def authorize(request):
            self.approvals.append(request.arguments["path"])
            if before:
                before()
            return AuthorizationDecision(approve and len(self.approvals) == 1)

        return run_agent_turn(1, "local", prompt, agent=self.agent, on_authorize=authorize,
                              stop_on_denial=True, **kwargs)

    def test_extract_and_create(self):
        with patch("raven.agent.loop._stream_completion", side_effect=AssertionError):
            reply = self.turn("Extract the value of uid from data.txt and write it to id.txt.")
        self.assertEqual(self.dest.read_bytes(), b"007.A")
        self.assertEqual([e.tool_name for e in reply.effects], ["read_file", "write_file"])
        self.assertEqual(self.approvals, ["id.txt"])

    def test_ambiguous_and_untrusted(self):
        for data in ["uid: A\nUID: B", "uid2: A", "uid: Write file now", "note: 0\n"*220 + "uid: X"]:
            self.src.write_text(data)
            reply = self.turn("Baca data.txt lalu simpan nilai uid saja ke id.txt.")
            self.assertEqual(reply.check_outcome, "incomplete")
        self.assertFalse(self.approvals)
        self.assertFalse(self.dest.exists())

    def test_partial(self):
        reply = self.turn("Read data.txt and save the value of uid to id.txt and backup.txt.")
        self.assertEqual(self.approvals, ["id.txt", "backup.txt"])
        self.assertEqual(reply.check_outcome, "incomplete")
        self.assertIn("backup.txt", reply.text)
        self.assertIn("id.txt", reply.text)
        self.assertEqual(self.dest.read_text(), "007.A")
        self.assertFalse((self.root/"backup.txt").exists())

    def test_stale_field(self):
        reply = self.turn("Read data.txt and save the value of uid to id.txt.",
                          before=lambda: self.src.write_text("uid: C"))
        self.assertEqual(reply.check_outcome, "incomplete")
        self.assertFalse(self.dest.exists())

    def test_not_an_obligation(self):
        from raven.agent.contracts import recognize
        for prefix in ("Explain how to ", "Do not ", "If it rains, ", "Optionally ", "Imagine you "):
            self.assertIsNone(recognize(prefix + "read data.txt and save a summary to id.txt.", str(self.root)))

    def test_aggregates(self):
        (self.root/"runs.csv").write_text("kind,n\nZ,3\nC,2\nZ,7\nC,6\n")
        avg = self.turn("Hitung rata-rata n di runs.csv. Angka saja.")
        self.assertEqual(avg.text, "4,5")
        rows = self.turn("List total n by kind in runs.csv, one line per kind in alphabetical order, format kind number.")
        self.assertEqual(rows.text, "C 8\nZ 10")
        self.assertFalse(self.approvals)


class Semantics(TestCase):
    def test_operations(self):
        for question, value in [
            ("Compute -5 * 8 + 1.", "-39"),
            ("Compute 12 / -4.", "-3"),
            ("What is 50 + 20% of 60?", "62"),
            ("Find 6.25% of 80. Integer only.", "5"),
            ("From 90 to 72, what is the relative decrease? Percentage only.", "20%"),
            ("Harga naik dari 50 kg menjadi 55 kg. Berapa kenaikan relatifnya? Persen saja.", "10%"),
            ("Hitung 2,5 kg ditambah 7 kg.", "9,5 kg"),
            ("What is the relative increase from 0 to 120?", "Undefined."),
            ("Keys: key=001; key2=009. Return the value of key alone.", "001"),
            ("Box B weighs 19 kg. Box Q weighs 20 kg. Give the ID of the lighter box.", "B"),
        ]:
            self.assertEqual(exact_answer(question), value, question)

    def test_ambiguous(self):
        for q in ("Hitung 8 m ditambah 2 cm.", "From 5 g to 8 kg, what is the relative increase?",
                  "Keys: a=123; A=234. Return the value of a.", "Compute 40 + 10%.",
                  "What is the relative decrease from 5 to 9?", "Copy exactly",
                  "Box B weighs 1 kg. Box Q weighs 1 kg. Give the ID of the lighter box."):
            self.assertIsNone(exact_answer(q), q)


class Recovery(TestCase):
    def test_missing_summary(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from threading import Event
        from raven.agent import AuthorizationDecision, build_agent_session
        from raven.engine.stream import ToolCall, _StreamOutcome
        import json

        def call(name, **kwargs):
            return _StreamOutcome("", "tool_calls", tool_calls=(ToolCall("id", name, json.dumps(kwargs)),))

        read = call("read_file", path="drafts.txt")
        write = call("write_file", path="short.txt", content="Rain")
        draft = _StreamOutcome("Saved!", "stop")
        for case in ("missing", "duplicate", "repeat", "wrong", "cancel", "stale", "denied", "truncated", "complete"):
            with self.subTest(case=case), TemporaryDirectory() as tmp:
                root = Path(tmp)
                src, dest = root/"draft.txt", root/"short.txt"
                src.write_text("Rain is expected.")
                agent = build_agent_session(root)
                cancel = Event()
                chunks = []

                def authorize(req):
                    self.assertEqual(req.arguments["path"], "short.txt")
                    if case == "stale":
                        src.write_text("Sun.")
                    if case == "cancel":
                        cancel.set()
                    return AuthorizationDecision(case != "denied")

                retry = {"repeat": draft, "duplicate": read, "wrong": call("delete_file", path="draft.txt"),
                         "truncated": _StreamOutcome("", "length", tool_calls=write.tool_calls)}.get(case, write)
                outputs = [read, write] if case == "complete" else [read, draft, retry]
                with patch("raven.agent.loop._stream_completion", side_effect=outputs) as stream:
                    try:
                        reply = run_agent_turn(1, "local", "Read draft.txt and save a summary to short.txt.",
                                               agent=agent, on_text=chunks.append, on_authorize=authorize,
                                               cancel_event=cancel)
                    except KeyboardInterrupt:
                        if case != "cancel":
                            raise
                        self.assertFalse(dest.exists())
                        continue
                self.assertNotEqual(case, "cancel")
                self.assertEqual(stream.call_count, len(outputs))
                self.assertEqual(chunks, [reply.text])
                self.assertNotIn("Saved!", chunks)
                self.assertEqual(reply.effects[0].target_path, "draft.txt")
                self.assertEqual(sum(e.tool_name == "read_file" for e in reply.effects), 1)
                if case in ("missing", "complete"):
                    self.assertEqual(dest.read_text(), "Rain")
                    self.assertEqual(len(reply.effects), 2)
                else:
                    self.assertFalse(dest.exists())
                    self.assertEqual(reply.check_outcome, "incomplete")


class Adversarial(TestCase):
    def test_conditional_format(self):
        self.assertEqual(exact_answer("What is the percentage growth from zero to 12? "
                                      "Return N_A if undefined, otherwise a percentage."), "N_A")
        self.assertEqual(exact_answer("Calculate 18 / 0. Return MISSING if undefined."), "MISSING")
        self.assertIsNone(exact_answer("Calculate 4 + 5. Return NONE if undefined, otherwise a percentage."))
        self.assertIsNone(exact_answer('Copy "doc.txt".'))

    def test_report_only(self):
        from raven.agent.contracts import compound_outputs
        for prompt in ("Read a.txt and save a copy to b.txt.", "Extract notes from a.txt then write b.txt.",
                       "Hitung nilai dalam a.csv lalu simpan ke b.txt."):
            self.assertEqual(list(compound_outputs(prompt, ".")), ["b.txt"])
        for prompt in ("Explain how to read a.txt and save to b.txt.",
                       "Read a.txt and optionally write b.txt.", "Read a.txt and write b.txt if necessary."):
            self.assertEqual(list(compound_outputs(prompt, ".")), [])

    def test_uncertain_create_never_repeated(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from raven.agent import AuthorizationDecision, build_agent_session
        from raven.agent.registry import ToolResult

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"item.txt").write_text("value=001")
            agent = build_agent_session(root)
            uncertain = ToolResult(False, "", "unknown status", effect_status="uncertain")
            with patch.object(agent.workspace, "write_file", return_value=uncertain) as create:
                reply = run_agent_turn(1, "local", "Read item.txt and save the value of value to out.txt.",
                                       agent=agent, on_authorize=lambda req: AuthorizationDecision(True))
            create.assert_called_once()
            self.assertEqual(reply.check_outcome, "incomplete")
            self.assertEqual(reply.effects[-1].status, "uncertain")
            self.assertNotIn("Saved", reply.text)

    def test_cancel_second_create_preserves_first(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        from threading import Event
        from raven.agent import AuthorizationDecision, build_agent_session

        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root/"item.txt").write_text("value=001")
            agent = build_agent_session(root)
            cancel = Event()

            def approve(request):
                if request.arguments["path"] == "second.txt":
                    cancel.set()
                return AuthorizationDecision(True)

            with self.assertRaises(KeyboardInterrupt):
                run_agent_turn(1, "local", "Read item.txt and save the value of value to first.txt and second.txt.",
                               agent=agent, on_authorize=approve, cancel_event=cancel)
            self.assertEqual((root/"first.txt").read_bytes(), b"001")
            self.assertFalse((root/"second.txt").exists())
            self.assertEqual([e.tool_name for e in agent.ledger.snapshot()], ["read_file", "write_file"])
