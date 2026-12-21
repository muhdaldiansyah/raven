from .evaluator import grade,execute
from summarize import rows
import gzip,json
p=dict(prompt='def f(x):\n    """add one"""\n',entry_point='f',test='def check(f):\n    assert f(1)==2')
def tests():
 for code,expected in [('    return x+1','pass'),('return x+1','pass'),('def f(x):\n    return x+1','pass'),('```python\ndef f(x):\n    return x+1\n```','pass'),('if x:\n    return x+1\nreturn 0','pass'),('def f(y): return y+1','signature'),('return x','wrong'),('return 1/0','runtime'),('def f(x): return 1\ndef f(x): return x+1','signature')]:
  assert grade(p,code)['normalized']==expected,code
 assert grade(p,'return x+1')['raw']!='pass'
 for code in ["open('/etc/hosts')","import socket;socket.socket().connect(('127.0.0.1',1))","import os;os.kill(os.getppid(),0)","import os;os.fork()","import os;assert os.environ.get('HOME') is not None"]:
  assert execute(code) in ('runtime','wrong')
 with gzip.open('artifacts/he.gz') as f:d=list(map(json.loads,f))
 for r in rows('B')+rows('expand'):
  if int(r['id']) in (80,87,97,122,157) and r['mode']=='native':
   assert grade(d[int(r['id'])],r['completion'])['normalized']=='pass'
 print('sandbox and evaluator OK')
if __name__=='__main__':tests()
