from analyze import ARMS, IDS, HERE, LABELS, cases, correct, invalid, truth, hist, metrics, paired, old, rows, summary


def table(head,values):
    def line(seq):
        return "| "+" | ".join(str(x).replace("|","\\|") for x in seq)+" |"
    print(line(head),line(["---"]*len(head)),*map(line,values),sep="\n")
    print()


def pct(f):
    return "—" if f is None else f"{100*f:.2f}%"


def times(v):
    return "—" if v is None else f"{v['median']:.2f} / {v['p95']:.2f}"


def col(m):
    return [m["correct"],pct(m["accuracy"])," – ".join(map(pct,m["wilson95"])),pct(m["valid_rate"]),
            pct(m["invalid_rate"]),pct(m["conditional"]),pct(m["balanced"]),
            *[pct(m['classes'][k][v]) for k in ('SEARCH','LOCAL') for v in ['precision','recall','f1']],
            m["requests"],m["input_tokens"],m["output_tokens"],m["candidate_scores"],
            times(m["ttft"]),times(m["decision"]),times(m["total"]),times(m["valid_prefix"]),
            round(m["total"]["total"],2),round(m["decode_tps"]["median"],2) if m["decode_tps"] else "—",
            round(m["resources"]["server_peak_GiB"],3),round(m["resources"]["combined_peak_GiB"],3),
            m["resources"]["swap_MiB"]["growth"],str(dict(m["resources"]["pressure"]))]


fields=["Benar dari 40","Akurasi","Wilson 95%","Valid","Invalid","Akurasi bersyarat","Balanced accuracy",
        "Presisi SEARCH","Recall SEARCH","F1 SEARCH","Presisi LOCAL","Recall LOCAL","F1 LOCAL",
        "Inference","Token masukan","Token keluaran runtime","Kandidat dinilai",
        "TTFT","Keputusan final","Latensi total","Prefiks label valid","Jumlah durasi (detik)",
        "Decode median (token/detik)","RSS server puncak (GiB)","RSS gabungan puncak (GiB)","Δ swap sistem (MiB)","Tekanan (kode dan jumlah sampel)"]
print("## Perbandingan mekanisme\n")
print("Waktu berpasangan ditulis sebagai median / p95 dalam detik. Keputusan final memerlukan validasi seluruh respons. Waktu prefiks bersifat diagnostik. D memakai waktu hingga skor tersedia.\n")
table(["Metrik","A Combined","B Isolated","C Grammar","D Scoring"],zip(fields,*[col(metrics[a]) for a in ARMS],strict=True))
print("## Matriks keputusan dan akurasi kategori\n")
table(["Arm","Expected","LOCAL","SEARCH","INVALID"],[[a,k,*[metrics[a]["confusion"][k][v] for v in LABELS]] for a in ARMS for k in LABELS[:2]])
table(["Kategori",*ARMS],[[k,*[pct(metrics[a]["categories"][k]) for a in ARMS]] for k in metrics["A"]["categories"]])
print("## Transisi berpasangan\n")
print("Benar (T), salah dengan label sah (S), invalid (I). Semua sembilan sel eksklusif. Uji McNemar menggabungkan S dan I sebagai gagal. Delta dihitung arm kedua dikurangi arm pertama.\n")
table(["Pasangan","T→T","T→S","T→I","S→T","S→S","S→I","I→T","I→S","I→I","p eksak"],
      [[p,*map(len,r["grid"].values()),f"{r['exact_p']:.6g}"] for p,r in paired.items()])
table(["Pasangan","Kehilangan","Pemulihan","Δ poin","Median Δ detik","Total Δ detik","Δ inference","Δ token masuk","Δ token keluar"],
      [[p,len(r["correct_to_failure"]),len(r["failure_to_correct"]),r["accuracy_delta_pp"],
        round(r["latency_delta"]["median"],3),round(r["latency_delta"]["total"],2),
        *[r["cost_delta"][k] for k in ("requests","input_tokens","output_tokens")]] for p,r in paired.items()])
print("## Sepuluh respons invalid historis\n")
table(["ID","Awal teks V3","Expected",*ARMS],[[i,repr(hist[i]["model"][0]["text"][:18]).replace("*","\\*"),truth[i],*[rows[a][i]["route"] for a in ARMS]] for i in old])
print("## Skor kandidat pada posisi pertama\n")
print("Log-probabilitas setelah normalisasi kosakata penuh. Δ dalam nat adalah log P(SEARCH) dikurangi log P(LOCAL). Proporsi relatif hanya di antara dua token.\n")
table(["ID","log P(LOCAL)","log P(SEARCH)","Δ","Relatif LOCAL","Relatif SEARCH","Benar"],[
       [i,*[f"{r['logp'][k]:.5f}" for k in LABELS[:2]],f"{r['margin']:.5f}",
        *[pct(r["relative"][k]) for k in LABELS[:2]],"ya" if i in correct["D"] else "tidak"]
       for i,r in rows["D"].items() if "logp" in r])
print("## Seluruh pertanyaan\n")
def diagnosis(i):
    notes=[]
    for a in ARMS:
        r=rows[a][i]
        if r.get("error"):
            notes.append(a+" teknis")
        elif i in invalid[a]:
            notes.append(a+" format"+(" (batas token)" if r.get("finish")=="length" else ""))
        elif i not in correct[a]:
            notes.append(a+" salah rute")
    return ", ".join(notes) or "Semua tepat"


table(["ID","Pertanyaan","Expected",*ARMS,"Diagnosis"],[[i,c["question"],truth[i],*[rows[a][i]["route"] for a in ARMS],diagnosis(i)] for c in cases for i in [c["id"]]])
