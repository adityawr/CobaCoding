-- Contoh query analitik CACM untuk database v3.0 (SQLite). Seluruh data sintetis.
-- Setiap query adalah satu SELECT/WITH sehingga dapat dipakai sebagai kandidat skenario.

-- Q01. Peta konglomerasi keuangan: jumlah LJK per sektor dan prinsip operasi
SELECT id_konglomerasi, nama_konglomerasi, kategori_pengendali, jenis_struktur, status_pikk,
       COUNT(*) AS jumlah_ljk,
       SUM(kode_sektor = 'BANK') AS bank, SUM(prefix_entitas = 'INS') AS asuransi,
       SUM(prinsip_operasi = 'Syariah') AS syariah,
       GROUP_CONCAT(DISTINCT kode_sektor) AS sektor
FROM v_struktur_konglomerasi
GROUP BY id_konglomerasi, nama_konglomerasi, kategori_pengendali, jenis_struktur, status_pikk
ORDER BY jumlah_ljk DESC;

-- Q02. Total aset dan kontrol tidak patuh per konglomerasi (TW-2026-3)
SELECT k.id_konglomerasi, k.nama_konglomerasi, COUNT(DISTINCT a.id_entitas) AS anggota,
       SUM(l.total_aset_rupiah) AS total_aset_rupiah,
       SUM(CASE WHEN h.hasil = 'Tidak Patuh' THEN 1 ELSE 0 END) AS kontrol_tidak_patuh
FROM master_konglomerasi_keuangan k
JOIN anggota_konglomerasi a ON a.id_konglomerasi = k.id_konglomerasi AND a.tanggal_keluar IS NULL
LEFT JOIN laporan_keuangan_entitas l ON l.id_entitas = a.id_entitas AND l.id_triwulan = 'TW-2026-3'
LEFT JOIN hasil_uji_kontrol h ON h.id_entitas = a.id_entitas AND h.id_triwulan = 'TW-2026-3'
GROUP BY k.id_konglomerasi, k.nama_konglomerasi
ORDER BY kontrol_tidak_patuh DESC;

-- Q03. Bank per kategori kepemilikan, prinsip operasi, dan KBMI
SELECT p.kategori_kepemilikan, e.prinsip_operasi, p.kelompok_bank_kbmi,
       COUNT(*) AS jumlah_bank, SUM(p.id_konglomerasi IS NOT NULL) AS anggota_konglomerasi
FROM master_entitas e JOIN profil_entitas p ON p.id_entitas = e.id_entitas
WHERE e.id_entitas LIKE 'BANK-%' AND p.nama_lembaga_nyata = 0
GROUP BY p.kategori_kepemilikan, e.prinsip_operasi, p.kelompok_bank_kbmi
ORDER BY jumlah_bank DESC;

-- Q04. Rangkap jabatan pengurus aktif lintas LJK
SELECT id_orang, nama_lengkap, jumlah_entitas, jumlah_jabatan_direksi, daftar_jabatan
FROM v_rangkap_jabatan
ORDER BY jumlah_jabatan_direksi DESC, jumlah_entitas DESC;

-- Q05. Hubungan keluarga antara direksi dan komisaris pada LJK yang sama
SELECT g1.id_entitas, h.jenis_hubungan, g1.id_orang AS id_orang_direksi, g2.id_orang AS id_orang_komisaris
FROM hubungan_keluarga h
JOIN pengurus_entitas g1 ON g1.id_orang IN (h.id_orang_1, h.id_orang_2) AND g1.status_jabatan = 'Aktif' AND g1.organ = 'Direksi'
JOIN pengurus_entitas g2 ON g2.id_orang IN (h.id_orang_1, h.id_orang_2) AND g2.id_orang <> g1.id_orang
     AND g2.status_jabatan = 'Aktif' AND g2.organ = 'Dewan Komisaris' AND g2.id_entitas = g1.id_entitas;

-- Q06. Pengurus aktif yang belum memiliki penilaian kemampuan dan kepatutan berpredikat Lulus
SELECT g.id_entitas, g.id_pengurus, g.organ, g.jabatan, g.tanggal_mulai, o.id_orang
FROM pengurus_entitas g JOIN master_orang o ON o.id_orang = g.id_orang
WHERE g.status_jabatan = 'Aktif'
  AND NOT EXISTS (SELECT 1 FROM penilaian_kemampuan_kepatutan f
                  WHERE f.id_orang = g.id_orang AND f.id_entitas = g.id_entitas AND f.predikat = 'Lulus');

-- Q07. Penyediaan dana ke pihak terkait di atas 10 persen modal (ambang pengujian) tanpa persetujuan komisaris
SELECT t.id_entitas, t.tanggal_transaksi, t.hubungan, t.jenis_transaksi, t.nilai_rupiah, t.persen_dari_modal,
       t.disetujui_komisaris, t.syarat_wajar
FROM transaksi_pihak_terkait t
WHERE t.persen_dari_modal > 10 AND t.disetujui_komisaris = 0
ORDER BY t.persen_dari_modal DESC;

-- Q08. NPL bank memburuk tiga triwulan berturut-turut di 2026, tetapi peringkat komposit tetap 1-2
WITH r AS (
  SELECT id_entitas,
         MAX(CASE WHEN id_triwulan = 'TW-2026-1' THEN npl_gross_persen END) AS q1,
         MAX(CASE WHEN id_triwulan = 'TW-2026-2' THEN npl_gross_persen END) AS q2,
         MAX(CASE WHEN id_triwulan = 'TW-2026-3' THEN npl_gross_persen END) AS q3
  FROM rasio_bank_triwulanan GROUP BY id_entitas)
SELECT r.id_entitas, r.q1, r.q2, r.q3, t.peringkat_komposit
FROM r JOIN tingkat_kesehatan_entitas t ON t.id_entitas = r.id_entitas AND t.id_triwulan = 'TW-2026-2'
WHERE r.q1 < r.q2 AND r.q2 < r.q3 AND t.peringkat_komposit <= 2;

-- Q09. Lonjakan LTKM Q3-2026 dibanding rata-rata 2025
WITH base AS (SELECT id_entitas, AVG(jumlah_ltkm) AS rata_2025 FROM pelaporan_apu_ppt WHERE bulan_laporan LIKE '2025-%' GROUP BY id_entitas),
     q3 AS (SELECT id_entitas, AVG(jumlah_ltkm) AS rata_q3, MIN(cdd_lengkap_persen) AS cdd_min
            FROM pelaporan_apu_ppt WHERE bulan_laporan BETWEEN '2026-07' AND '2026-09' GROUP BY id_entitas)
SELECT q3.id_entitas, base.rata_2025, q3.rata_q3, q3.cdd_min
FROM q3 JOIN base ON base.id_entitas = q3.id_entitas
WHERE q3.rata_q3 > 3 * MAX(base.rata_2025, 1)   -- baseline 0 diperlakukan sebagai 1 agar entitas tanpa riwayat LTKM tetap terdeteksi
ORDER BY q3.rata_q3 / MAX(base.rata_2025, 1) DESC;

-- Q10. Status kepatuhan per regulasi pada TW-2026-3
SELECT regulasi, judul_regulasi, area_kontrol, COUNT(*) AS diuji,
       SUM(hasil = 'Tidak Patuh') AS tidak_patuh
FROM v_kepatuhan_regulasi_entitas
WHERE id_triwulan = 'TW-2026-3'
GROUP BY regulasi, judul_regulasi, area_kontrol
ORDER BY tidak_patuh DESC;

-- Q11. Profil 360 entitas dengan sanksi aktif dan temuan terbuka
SELECT id_entitas, nama_entitas, kode_sektor, kategori_kepemilikan, nama_konglomerasi, peringkat_komposit,
       sanksi_aktif, temuan_terbuka, pengaduan_belum_selesai, kontrol_tidak_patuh_tw_terakhir, insiden_ti
FROM v_profil_360_entitas
WHERE sanksi_aktif > 0 AND temuan_terbuka > 0
ORDER BY sanksi_aktif DESC, kontrol_tidak_patuh_tw_terakhir DESC;

-- Q12. Insiden siber yang dilaporkan lebih dari 24 jam (ambang pengujian) atau melibatkan data pribadi
SELECT id_entitas, waktu_kejadian, kategori_insiden, tingkat_dampak, jam_ke_pelaporan, melibatkan_data_pribadi
FROM insiden_ti_siber
WHERE jam_ke_pelaporan > 24 OR jam_ke_pelaporan IS NULL OR melibatkan_data_pribadi = 1
ORDER BY waktu_kejadian DESC;
