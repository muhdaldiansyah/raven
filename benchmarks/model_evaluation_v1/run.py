"""One model per process. JSONL including generated code stays under ignored runs/."""

import argparse
import os
import sys
from contextlib import contextmanager
from time import perf_counter as clock

from raven.paths import workspace_lock

from .probe import MLX, Health, emit
from .tasks import CASES, THINK, grade, question


class Kapitsa:
    def __init__(self, manager):
        self.port, self.alias, self.child, _ = manager.runtime
        if "Kapitsa 0.2.45" not in str(manager.identity) or "MTP depth 4" not in str(manager.identity):
            raise RuntimeError("Expected the selected Qwen Kapitsa MTP setup")

    def generate(self, prompt, limit, thinking=False):
        from raven.engine.stream import _stream_completion

        start = clock()
        ticks = []
        payload = dict(
            model=self.alias,
            messages=[dict(role="user", content=prompt)],
            temperature=0,
            stream=True,
            max_tokens=limit,
            stream_options={"include_usage": True},
            chat_template_kwargs={"enable_thinking": False},
        )
        reply = _stream_completion(
            self.port,
            self.alias,
            payload,
            on_text=lambda _: ticks.append(clock()),
            child_poll=self.child.poll,
        )
        end = clock()
        first = (ticks[0] if ticks else end) - start
        return dict(
            input=reply.input_tokens,
            output=reply.output_tokens,
            finish=reply.finish,
            seconds=end - start,
            ttft=first,
            decode=reply.decode_tps,
            prefill=reply.input_tokens / first,
            text=reply.text,
        )


@contextmanager
def backend(key, health):
    if key == "k":
        from raven.chat.session import ConversationSession
        from raven.models.manager import managed_models

        start = clock()
        with managed_models(session=ConversationSession(), max_tokens=1024) as manager:
            manager.confirm_idle()
            model = Kapitsa(manager)
            health.child = model.child.pid
            emit(model=key, load_s=clock() - start, identity=str(manager.identity))
            yield model
            health.child = None
    else:
        with workspace_lock():
            yield MLX(key, health)


def panel(model, key, health):
    emit(warmup=model.generate("Answer only OK.", 8))
    for thinking in [False, True] if key == "n" else [False]:
        for name, prompt, expected, limit in CASES:
            if thinking and name not in THINK:
                continue
            health.check()
            result = model.generate(question(name, prompt), limit, thinking)
            text = result["text"]
            if thinking:
                # Never store reasoning content.
                _, close, text = text.partition("</think>")
                result["text"] = text
            start = clock()
            verdict = grade(name, text, expected) if not thinking or close else "no final"
            emit(case=name, thinking=thinking, verdict=verdict, grade_s=clock() - start, **result)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("model", choices=("q", "k", "n"))
    parser.add_argument("--assisted", action="store_true")
    args = parser.parse_args()
    if sys.platform != "darwin" or not __debug__:
        parser.error("Requires macOS and enabled assertions")
    os.umask(0o077)
    health = Health()
    try:
        with backend(args.model, health) as model:
            if args.assisted:
                from .assisted import evaluate

                evaluate(model, args.model, health)
            else:
                panel(model, args.model, health)
    finally:
        health.close()


if __name__ == "__main__":
    main()
