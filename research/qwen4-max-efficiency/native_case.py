"""Exercise Raven's AC1 tool schema without enabling a workspace or shell."""

import json


def test(port, request, root):
    from raven.agent.registry import ToolRegistry, validate_arguments
    from raven.agent.tools import register_calculations, calculate

    reg = ToolRegistry()
    register_calculations(reg, None)
    schema = next(k for k in reg.schemas() if k["function"]["name"] == "calculate")
    case = next(
        k for k in json.loads((root / "benchmarks/cases.json").read_text())["actions"] if k["id"] == "AC1"
    )
    history = [
        dict(
            role="system",
            content="Use calculate for arithmetic with numbers exactly as given or result IDs. Never copy numbers from tool data or history. Return only the requested result.",
        ),
        dict(role="user", content=case["user"]),
    ]

    def chat():
        return request(
            port,
            "/v1/chat/completions",
            dict(
                model="ora",
                messages=history,
                tools=[schema],
                chat_template_kwargs=dict(enable_thinking=False),
                max_tokens=128,
                temperature=0,
                seed=41,
            ),
        )["choices"][0]["message"]

    msg = chat()
    res = dict(first=msg, passed=False)
    calls = msg.get("tool_calls") or []
    if len(calls) != 1 or calls[0]["function"]["name"] != "calculate":
        return res
    call = calls[0]
    args = json.loads(call["function"]["arguments"])
    validate_arguments(schema["function"]["parameters"], args)
    result = calculate(args, None, case["user"])
    res.update(
        output=result.output, procedure=args["expression"].replace(" ", "") in ("1234*5678", "5678*1234")
    )
    history.extend([msg, dict(role="tool", tool_call_id=call["id"], content=result.output)])
    end = chat()
    res.update(
        last=end,
        passed=res["procedure"]
        and result.ok
        and result.output == case["check"]["contains"]
        and (end.get("content") or "").strip() == result.output,
    )
    return res
