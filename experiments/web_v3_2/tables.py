"""Generate report tables from the frozen panel and audit logs."""
from .analyze import ARMS, arms, categories, cases, dev, good, ids, meta, oracle, pair, pairs, prob, rows, summary


def table(head, body):
    def line(items):
        return "| " + " | ".join(str(i).replace("|","\\|").replace("\n"," ") for i in items) + " |"
    print(line(head),line(['---']*len(head)),*map(line,body),sep="\n")
    print()


def pct(v):
    return '—' if v is None else f'{100*v:.2f}%'


def num(v):
    return '—' if v is None else f'{v:.3f}'


def metrics(m):
    return [f'{m["correct"]}/{m["n"]}',pct(m["accuracy"])," – ".join(map(pct,m["ci"])),pct(m["balanced"]),
            pct(m["valid_rate"]),pct(m["invalid_rate"]),
            *[pct(m["classes"][k][s]) for k in ("SEARCH","LOCAL") for s in ("precision","recall","f1")],
            pct(m["macro_f1"]),m["fp"],m["fn"]]


fields=['Benar','Akurasi','Wilson 95%','Balanced accuracy','Valid','Invalid','Presisi SEARCH','Recall SEARCH',
        'F1 SEARCH','Presisi LOCAL','Recall LOCAL','F1 LOCAL','Macro F1','Positif palsu','Negatif palsu']
print("## Metrik utama\n")
table(["Metrik","C Grammar","D Scoring"],zip(fields,*[metrics(arms[a]) for a in ARMS],strict=True))
print("## Generalisasi\n")
table(["Metrik","C V3.1","C V3.2","D V3.1","D V3.2"],zip(fields,*[metrics(t[a]) for a in ARMS for t in (dev,arms)],strict=True))
print("## Matriks keputusan\n")
table(["Arm","Expected","LOCAL","SEARCH","INVALID"],[[a,k,*v.values()] for a in ARMS for k,v in arms[a]['matrix'].items()])
print("## Kategori dan pasangan kontras\n")
table(["Kategori","Jumlah","C","D"],[[cat,len(g),*[f"{len(g & good[a])}/{len(g)} ({pct(len(g & good[a])/len(g))})" for a in ARMS]] for cat,g in categories.items()])
table(["Pasangan","ID LOCAL","ID SEARCH","C benar","D benar"],[
 [p,*[next(i for i in g if oracle[i]==s) for s in ("LOCAL","SEARCH")],*[f"{len(g & good[a])}/2" for a in ARMS]]
 for p,g in sorted(pairs.items(),key=lambda kv:int(kv[0]))])
print("## Distribusi skor D\n")
for label,groups,key in [('Massa dua kandidat',['<0,01%','0,01–<1%','1–<10%','10–<50%','≥50%'],'mass'),
                         ('Proporsi relatif pemenang',['50–<60%','60–<75%','75–<90%','90–<95%','≥95%'],'relative'),
                         ('Peringkat pemenang',['1–10','11–100','101–1.000','1.001–10.000','>10.000'],'by_rank')]:
    table([label,'N','Benar','Akurasi','FP','FN','Rerata absolut Δ','Rerata Δ','ID salah'],
          [[g,r['n'],r['correct'],pct(r['accuracy']),r['fp'],r['fn'],num(r['mean_abs']),num(r['signed']),r['wrong'] or '—']
           for g,r in zip(groups,prob[key])])
table(["Batas top-k","Pemenang di luar","Minimal satu kandidat di luar","Akurasi saat pemenang di luar"],
      [[k,r['winner_outside']['n'],r['missing_either'],pct(r['winner_outside']['accuracy'])] for k,r in prob['topk'].items()])
print("## Latensi dan sumber daya\n")
def efficiency(m):
    r=m['resources']
    return [m['requests'],m["input"]["total"],m["output"]["total"],
            *[num(m["seconds"][k]) for k in ("mean","median","p95","total")],
            *[num(m["ttft"][k]) if m["ttft"] else '—' for k in ('median','p95')],
            num(m["decode_tps"]["median"]) if m["decode_tps"] else '—',
            num(m["model_s"]["mean"]),num(m["residual_s"]["mean"]),
            *[num(m["order"][o]["median"]) for o in ("CD","DC")],
            *[num(r[k]) for k in ("server","runner","combined")],
            *[r['pressure'].get(str(k),0) for k in (1,2,4)], r['swap_start'],r['swap_end'],r['growth']]
table(["Metrik","C Grammar","D Scoring"],zip(["Inference","Token masuk","Token keluar","Rerata (detik)","Median","P95","Total",
    "TTFT median","TTFT p95","Decode median (token/detik)","Rerata prompt + decode runtime","Rerata sisa durasi",
    "Median dalam urutan CD","Median dalam urutan DC","Puncak server (GiB)","Puncak runner (GiB)","Puncak gabungan (GiB)",
    "Sampel normal","Peringatan","Kritis","Swap awal (MiB)","Swap akhir (MiB)","Δ swap (MiB)"],
    *[efficiency(arms[a]) for a in ARMS],strict=True))
print("## Seluruh perbedaan dan kegagalan bersama\n")
def diagnosis(i):
    errs=[a for a in ARMS if i not in good[a]]
    if not errs:
        return "Keduanya tepat"
    if any(rows[a][i].get("error") for a in errs):
        return "Teknis"
    if any(rows[a][i]["route"]=="INVALID" for a in errs):
        return "Invalid"
    return "/".join(errs)+(" melewatkan verifikasi" if oracle[i]=="SEARCH" else " mencari tanpa kebutuhan")
print("Δ adalah log P(SEARCH) dikurangi log P(LOCAL) dalam nat. D mentah adalah teks satu token API yang diabaikan. Kolom peringkat berurutan LOCAL dan SEARCH.\n")
table(["ID","Pertanyaan","Expected","C","D","C mentah","Token C","D mentah","Peringkat L/S","Massa","Δ","Diagnosis"],
      [[i,cases[i],oracle[i],c['route'],d['route'],repr(c.get('text')),c.get('output'),repr(d.get('sample')),
        '/'.join(str(d.get('rank',{}).get(k)) for k in ('LOCAL','SEARCH')),f"{d.get('candidate_mass',0):.7%}",num(d.get("margin")),diagnosis(i)]
       for i in sorted(set(pair["disagreements"]+pair["both_failed"])) for c,d in [(rows['C'][i],rows['D'][i])]])
print("## Seluruh 80 pertanyaan\n")
table(["ID","Pertanyaan","Expected","C","D","Margin D","Diagnosis"],[
    [i,cases[i],oracle[i],rows['C'][i]['route'],rows['D'][i]['route'],num(rows['D'][i].get('margin')),diagnosis(i)] for i in sorted(ids)])
