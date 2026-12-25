# RAVEN Qwen4 Maximum Local Inference Efficiency

Tentukan kinerja praktis dan efisiensi memori Qwen4-35B-A3B Ora 2,6 bpw pada MacBook Air M2 16 GiB. Uji sasaran 20/25/30 tok/s dan memori 8/6/4 GB tanpa mengorbankan kualitas, keamanan termal, operasi lokal atau keadaan kerja pengguna. Tidak ada perubahan default, merge, push atau penggantian bobot. Dugaan utama bahwa pengurangan jumlah lintasan target melalui MTP bisa mengalahkan biaya verifikasi diuji dengan pasangan greedy, lalu konfirmasi sesi panjang. Ikuti STATE.json, PROGRESS.md dan stream kejadian, periksa raw sebelum mengulang.
