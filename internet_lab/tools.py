"""Iteration 007: compact tool schemas and strict model-call validation."""
import json
import re
import unicodedata
from dataclasses import dataclass
from internet_lab.search import FILTERS

ARMS=("baseline","two_inferred","two","three")
MAX_ARG_BYTES=4096

class ToolError(ValueError):
    pass

def string(description,limit):
    return {"type":"string","description":description,"minLength":1,"maxLength":limit}

def schema(name,description,properties,required):
    return {"type":"function","function":{"name":name,"description":description,
        "parameters":{"type":"object","properties":properties,"required":required,
                      "additionalProperties":False}}}

def schemas(arm):
    if arm not in ARMS: raise ToolError("unknown_arm")
    props={"query":string("Concise non-sensitive public search terms; preserve historical dates.",300)}
    if arm!="baseline":
        props["freshness"]={"type":"string","enum":list(FILTERS)}
        if arm!="two_inferred":
            props["mode"]={"type":"string","enum":["web","news"]}
    result=[schema("web_search","Discover public web sources.",props,["query"])]
    if arm!="baseline":
        result.append(schema("web_fetch","Read an authorized source. Optional query locates passages, locally if cached.",
            {"target":string("Registered source ID as a string or exact authorized URL.",2048),
             "query":string("Optional local passage query; never sent to origin.",300)},["target"]))
    if arm=="three":
        result.append(schema("web_find","Find passages in an already cached source without network.",
            {"source_id":string("Registered cached source ID.",6),"query":string("Local passage query.",300)},
            ["source_id","query"]))
    return result

def _pairs(pairs):
    d={}
    for k,v in pairs:
        if k in d: raise ToolError("duplicate_key")
        d[k]=v
    return d

def _constant(value):
    raise ToolError("nonfinite_number")

@dataclass(frozen=True)
class Call:
    name: str
    arguments: dict

def validate(arm, calls):
    if len(calls)!=1: raise ToolError("exactly_one_call")
    raw=calls[0]
    if not isinstance(raw.id,str) or not raw.id or len(raw.id)>128:
        raise ToolError("invalid_call_id")
    if not isinstance(raw.arguments,str) or len(raw.arguments.encode("utf-8"))>MAX_ARG_BYTES:
        raise ToolError("argument_limit")
    definitions={x["function"]["name"]:x["function"]["parameters"] for x in schemas(arm)}
    if raw.name not in definitions: raise ToolError("unknown_tool")
    try:
        args=json.loads(raw.arguments,object_pairs_hook=_pairs,parse_constant=_constant)
    except (ValueError,RecursionError,UnicodeError) as exc:
        raise ToolError("invalid_json") from exc
    rule=definitions[raw.name]
    if not isinstance(args,dict) or set(args)-set(rule["properties"]) or not set(rule["required"])<=set(args):
        raise ToolError("invalid_keys")
    for key,value in args.items():
        field=rule["properties"][key]
        if (not isinstance(value,str) or not value.strip() or len(value)>field.get("maxLength",300)
                or any(unicodedata.category(c).startswith("C") for c in value)):
            raise ToolError("invalid_string")
        if "enum" in field and value not in field["enum"]:
            raise ToolError("invalid_enum")
    if "source_id" in args and not re.fullmatch(r"[1-9][0-9]{0,5}",args["source_id"]):
        raise ToolError("invalid_source_id")
    if "target" in args and not (re.fullmatch(r"[1-9][0-9]{0,5}",args["target"])
            or args["target"].startswith(("https://","http://"))):
        raise ToolError("invalid_target")
    if raw.name=="web_search":
        args.setdefault("mode","web")
        args.setdefault("freshness","any")
    return Call(raw.name,args)
