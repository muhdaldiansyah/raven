"""Source review tied to V1 commit c74bd87. Never execute historical output here."""
from pathlib import Path
import json,sys
from collections import Counter
from summarize import rows

review={
83:('incomplete','no final result before limit'),
90:('edge','rejects duplicate minimum and picks first larger instead of minimum larger'),
101:('string','split ignores commas'),
108:('sign','negative floor division stalls or sign applied to every digit'),
115:('spec','rounding total instead of summing per-row ceilings'),
118:('control','self comparison always false or return first from left'),
125:('string','parity of character code in place of alphabet position'),
129:('grid','invalid adjacency includes current cell and diagonals'),
132:('spec','checks full balance instead of nested subsequence'),
146:('runtime','str minus int before len'),
157:('control','sorted list ignored by return expression'),
160:('spec','left fold ignores precedence')}
def main(dest):
 data=rows('B')+rows('expand')
 matrix={};counts=Counter()
 for x in data:
  i=int(x['id'])
  tags=[];reason=''
  if x['status']=='syntax':tags.append('indentation')
  if x['truncated']:tags.append('incomplete');reason='cut before final result'
  elif x['repaired']!='pass':
   tag,reason=review[i]
   tags.append(tag)
  if x['repaired']=='timeout':tags.append('timeout')
  counts.update(tags)
  matrix.setdefault(i,{})[x['mode']]=dict(original=x['status'],corrected=x['repaired'],tokens=x['tokens'],seconds=round(x['total_s'],4),tags=tags,reason=reason,code=x['completion'])
 assert len(matrix)==24 and len(data)==72
 result={'failures':counts}
 for field in ('original','corrected'):
  partition={format(i,'03b'):[] for i in range(8)}
  for i,d in sorted(matrix.items()):
   key=''.join(str(int(d[k][field]=='pass')) for k in ('native','trained','random'))
   partition[key].append(i)
  result[field]=partition
 print(result)
 dest.mkdir(exist_ok=True,parents=True)
 (dest/'matrix.json').write_text(json.dumps(matrix,indent=2))
 for d in matrix.values():
  for r in d.values():del r['code']
 (dest/'history.json').write_text(json.dumps(dict(result,matrix=matrix),indent=2))
if __name__=='__main__':main(Path(sys.argv[1]))
