import ast,textwrap
import re
import subprocess
import sys
import time
from pathlib import Path


def execute(code):
    with subprocess.Popen(
        [
            sys.executable,
            "-I",
            "-S",
            "-B",
            str(Path(__file__).with_name("worker.py").resolve()),
        ],
        env={},
        cwd="/",
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.DEVNULL,
    ) as p:
        if p.stdout.readline() != b"locked\n":
            raise RuntimeError("sandbox unavailable")
        p.stdin.write(code.encode())
        p.stdin.close()
        deadline = time.monotonic() + 4
        while p.poll() is None:
            rss = subprocess.run(
                ["ps", "-o", "rss=", "-p", str(p.pid)], capture_output=True
            ).stdout.strip()
            if rss and int(rss) > 192 * 1024:
                p.kill()
                return "memory"
            if time.monotonic() > deadline:
                p.kill()
                return "timeout"
            time.sleep(0.01)
        out = p.stdout.read()

        if p.returncode < 0:
            return "timeout" if p.returncode in (-9, -24) else "signal"
        if p.returncode == 2:
            return "syntax"
        if p.returncode==4: return "wrong"
        return "pass" if p.returncode == 0 and out.endswith(b"passed\n") else "runtime"



def signature(node):
 a=node.args
 return ([v.arg for v in a.posonlyargs],[v.arg for v in a.args],[v.arg for v in a.kwonlyargs],bool(a.vararg),bool(a.kwarg),[ast.dump(x) if x else None for x in a.defaults+a.kw_defaults])

def prepare(problem,source,normalize):
 prompt=problem['prompt']
 name=problem['entry_point']
 ref=next(n for n in ast.parse(prompt).body if isinstance(n,ast.FunctionDef) and n.name==name)
 imports='\n'.join(ast.unparse(x) for x in ast.parse(prompt).body if isinstance(x,(ast.Import,ast.ImportFrom)))
 if normalize:
  blocks=re.findall(r'^```(?:python|py)?[ \t]*\n(.*?)^\s*```[ \t]*$',source,re.M|re.S|re.I)
  if len(blocks)>1:return 'multiple_blocks',None
  source=blocks[0] if blocks else source
  source=textwrap.dedent(source.strip('\n'))
 full=re.search(r'^def\s+'+re.escape(name)+r'\s*\(',source,re.M)
 if full:program=imports+'\n'+source
 else:
  if normalize:source=textwrap.indent(source,'    ')
  program=prompt+'\n'+source
 try:tree=ast.parse(program)
 except (SyntaxError,ValueError):return 'syntax',None
 defs=[n for n in tree.body if isinstance(n,ast.FunctionDef) and n.name==name]
 if len(defs)!=1 or signature(defs[0])!=signature(ref):return 'signature',None
 if not full and len(tree.body)!=len(ast.parse(prompt).body):return 'indentation',None
 if any(isinstance(n,(ast.ClassDef,ast.FunctionDef)) and n.name=='check' for n in tree.body):return 'signature',None
 return 'ok',program

def grade(problem,text):
 results={};cache={}
 for key,flag in [('raw',False),('normalized',True)]:
  status,program=prepare(problem,text,flag)
  if program is not None:
   if program not in cache:
    cache[program]=execute(program+'\n'+problem['test']+'\ncheck('+problem['entry_point']+')')
   status=cache[program]
  results[key]=status
 results['assisted']=None
 return results
