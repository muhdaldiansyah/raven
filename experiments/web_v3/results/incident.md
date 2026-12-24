# Catatan insiden transport, 24 Desember 2026 UTC

07.14.51 B2 dan 07.14.57 C2 gagal sebelum ada koneksi. Python 3.15 memakai super(HTTPSConnection, self) pada konstruktor. Penggantian kelas di modul global http.client mengubah resolusi super dan memicu TypeError. Reproduksi lokal dengan instansiasi tanpa menghubungkan soket menghasilkan “HTTPSConnection.__init__() takes from 2 to 3 positional arguments but 5 positional arguments (and 2 keyword-only arguments) were given”.

Pada 07.15.05 pencatat dialihkan hanya di namespace salinan modul web_sources pada anak proses terisolasi. Kelas dasar tetap asli. Konstruktor menghasilkan port 443. Tidak ada penggantian data atau injeksi jawaban. Semua permintaan jaringan berikutnya memakai perbaikan. Dua kasus ini tetap bernilai nol, tanpa pengulangan inference. Keduanya dikeluarkan dari analisis tambahan dengan panel sepadan tanpa kegagalan teknis.

manifest.initial.json dan ../frozen.sha256 memuat hash asli, transport.initial.py kode sebelum perbaikan, repair.sha256 hash sesudahnya. manifest.json dipertahankan sesuai versi yang dapat dipakai untuk resume. Tidak ada perubahan pertanyaan, kunci, prompt, model, otorisasi, protokol atau skoring.
