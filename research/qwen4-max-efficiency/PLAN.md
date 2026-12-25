# Urutan kerja

1. Audit histori Git, sumber upstream dan perangkat. Verifikasi hash dan inventaris GGUF.
2. Jalankan kontrol berpasangan. Profilkan batas CPU–GPU, replay expert dan PLE secara terpisah.
3. Saring MTP, penempatan, cache, runtime dan konteks. Bekukan penilaian sebelum suite kualitas.
4. Bandingkan urutan ABCCBA dan ABBA. Pisahkan blok termal dan ukur MTP dengan fence.
5. Periksa ulang secara independen. Reproduksi lewat satu perintah. Isolasi regresi KV. Tutup tanpa perubahan produksi.

Hasil tiap tahap dan ketidakpastian ada di RESULTS.md, STATE.json dan FINAL_REPORT.md.
