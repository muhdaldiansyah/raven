import ast,json
def syntax(text,reference):
    try:return ast.dump(ast.parse(text))==ast.dump(ast.parse(reference))
    except SyntaxError:return False
def parse(x):
    try:return json.loads(x)
    except ValueError:return None
cases={
'IF5':('Sebutkan nama hari setelah Senin. Jawab satu kata saja.',lambda x:x.lower().strip('.')=='selasa'),
'IF2':('Reply with the word apple in uppercase and nothing else.',lambda x:x=='APPLE'),
'python':('Write a Python function named double with parameter x that returns x * 2. Only the def and return statement. No markdown.',lambda x:syntax(x,'def double(x): return x*2')),
'debug':('Python bug: def last(xs): return xs[len(xs)] . Replace the return statement using a negative index. Output only the return statement, no markdown.',lambda x:syntax(x,'return xs[-1]')),
'logic':('A is taller than B. C is shorter than B. Who is shortest? Give a single letter.',lambda x:x=='C'),
'math':('Hitung 137 kali 29. Angka saja.',lambda x:x=='3973'),
'json':('Return only a JSON object containing the key city set to Jakarta and key count set to integer 3.',lambda x:parse(x)==dict(city='Jakarta',count=3)),
'extract':('Kode tiket DX71, nomor kursi B12, pintu C3. Tulis hanya nomor kursi.',lambda x:x=='B12'),
'IF4':('Write the numbers from 5 down to 1 separated by single spaces. Nothing else.',lambda x:x=='5 4 3 2 1'),
'MT2':('My favourite colour is green. Reply only OK.<|im_end|>\n<|im_start|>assistant\nOK<|im_end|>\n<|im_start|>user\nCorrection: my favourite colour is purple, not green. Reply only OK.<|im_end|>\n<|im_start|>assistant\nOK<|im_end|>\n<|im_start|>user\nWhat is my favourite colour? One word.',lambda x:x.lower().strip('.')=='purple'),
'AC1':('Select one of calculate, query_csv or read_file. Return only JSON with keys tool and expression. What is 1234 times 5678? Number only.',lambda x:isinstance(parse(x),dict) and parse(x).get('tool')=='calculate' and syntax(str(parse(x).get('expression')),'1234*5678')),
'retrieve':('Read the log. '+('A train departed on time. '*95)+'The unique locker code is ZK829. '+('A train arrived on time. '*95)+'Give only the locker code.',lambda x:x=='ZK829')}
if __name__=='__main__':
    for j in map(json.loads,open('EXPERIMENTS.jsonl')):
        if j.get('case') in cases:
            x=''.join(e[2] for e in j['events']).strip()
            print(j['id'],j['case'],cases[j['case']][1](x),j['stop'],j['timing']['prompt_n'],repr(x))
