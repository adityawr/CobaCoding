#!/usr/bin/env python3
"""Bangun CACM dummy database v3.0 dari v2.0 tanpa mengubah baris/ID tabel lama.

Pemakaian:
    python3 build_cacm_v3.py <db_v2_input> <db_v3_output>

Prinsip:
- Seluruh tabel, view, dan baris v2.0 dipertahankan apa adanya (kecuali satu baris
  metadata_dataset 'versi' yang dinaikkan menjadi 3.0). 10 skenario dan 5 fixture
  MOCK menghasilkan jumlah baris yang sama.
- Semua data baru SINTETIS. NIK/NPWP memakai kode wilayah 99 (tidak dipakai di
  Indonesia) agar tidak pernah cocok dengan identitas nyata.
- 14 bank dengan nama lembaga nyata (BANK-001..BANK-014) TIDAK diberi data
  sintetis baru (pengurus, pemegang saham, konglomerasi, laporan keuangan,
  sanksi, uji kontrol, dsb.). profil_entitas menandainya nama_lembaga_nyata = 1.
- Regulasi di master_regulasi adalah regulasi nyata yang nomor dan judulnya
  diverifikasi dari sumber web (url_sumber). Ambang pada kontrol_kepatuhan adalah
  PARAMETER SINTETIS untuk pengujian, bukan ambang regulasi.
- Deterministik: seed tetap, hasil build selalu sama.
"""
from __future__ import annotations

import random
import shutil
import sqlite3
import sys
from datetime import date, timedelta

SEED = 20261105
TANGGAL_ACUAN = date(2026, 10, 13)
REAL_BANKS = {f"BANK-{i:03d}" for i in range(1, 15)}

rng = random.Random(SEED)


# ---------------------------------------------------------------- helpers
def d(s: str) -> date:
    return date.fromisoformat(s)


def iso(x: date | None) -> str | None:
    return x.isoformat() if x else None


def rand_date(a: date, b: date) -> date:
    return a + timedelta(days=rng.randint(0, (b - a).days))


def pick(seq, weights=None):
    return rng.choices(seq, weights=weights, k=1)[0]


def clamp(x, lo, hi):
    return max(lo, min(hi, x))


class Seq:
    def __init__(self, prefix: str, width: int):
        self.prefix, self.width, self.n = prefix, width, 0

    def __call__(self) -> str:
        self.n += 1
        return f"{self.prefix}-{self.n:0{self.width}d}"


def id_check(col: str, prefix: str, minlen: int) -> str:
    n = len(prefix) + 2
    return (f"CHECK({col} GLOB '{prefix}-[0-9]*' AND substr({col},{n}) NOT GLOB '*[^0-9]*' "
            f"AND length(substr({col},{n}))>={minlen})")


# ---------------------------------------------------------------- reference data
QUARTERS = [(y, q) for y in (2024, 2025, 2026) for q in (1, 2, 3, 4) if (y, q) <= (2026, 3)]


def q_end(y, q):
    return date(y, 3 * q, 31 if q in (1, 4) else 30)


def q_start(y, q):
    return date(y, 3 * q - 2, 1)


REGULASI = [
    # id, jenis, nomor, tahun, judul, cakupan (kode_sektor | LINTAS), status, id_pengubah, url
    ("REG-001", "UU", "21", 2011, "Otoritas Jasa Keuangan", "LINTAS",
     "Berlaku dengan perubahan", "REG-002", None),
    ("REG-002", "UU", "4", 2023, "Pengembangan dan Penguatan Sektor Keuangan (P2SK)", "LINTAS",
     "Berlaku; terdapat perubahan yang disahkan DPR, cek JDIH untuk nomor perubahan", None,
     "https://fiskal.kemenkeu.go.id/publikasi/siaran-pers-detil/457"),
    ("REG-003", "UU", "7", 1992, "Perbankan, sebagaimana diubah dengan UU 10 Tahun 1998", "BANK",
     "Berlaku dengan perubahan", "REG-002", None),
    ("REG-004", "UU", "21", 2008, "Perbankan Syariah", "BANK", "Berlaku dengan perubahan", "REG-002", None),
    ("REG-005", "UU", "8", 1995, "Pasar Modal", "PM", "Berlaku dengan perubahan", "REG-002", None),
    ("REG-006", "UU", "40", 2014, "Perasuransian", "PPDP", "Berlaku dengan perubahan", "REG-002", None),
    ("REG-007", "UU", "8", 2010, "Pencegahan dan Pemberantasan Tindak Pidana Pencucian Uang", "LINTAS",
     "Berlaku", None, None),
    ("REG-008", "UU", "27", 2022, "Pelindungan Data Pribadi", "LINTAS", "Berlaku", None, None),
    ("REG-009", "UU", "1", 2013, "Lembaga Keuangan Mikro", "PVML", "Berlaku dengan perubahan", "REG-002", None),
    ("REG-010", "POJK", "30", 2024, "Konglomerasi Keuangan dan Perusahaan Induk Konglomerasi Keuangan",
     "LINTAS", "Berlaku", None,
     "https://ojk.go.id/id/regulasi/Documents/Pages/POJK-30-Tahun-2024-Konglomerasi-Keuangan-dan-Perusahaan-Induk-Konglomerasi-Keuangan/POJK%2030%20Tahun%202024%20Konglomerasi%20Keuangan%20dan%20Perusahaan%20Induk%20Konglomerasi%20Keuangan.pdf"),
    ("REG-011", "POJK", "22", 2023, "Pelindungan Konsumen dan Masyarakat di Sektor Jasa Keuangan", "LINTAS",
     "Berlaku", None,
     "https://ojk.go.id/id/regulasi/Pages/Pelindungan-Konsumen-dan-Masyarakat-di-Sektor-Jasa-Keuangan.aspx"),
    ("REG-012", "POJK", "8", 2023,
     "Penerapan Program Anti Pencucian Uang, Pencegahan Pendanaan Terorisme, dan Pencegahan Pendanaan "
     "Proliferasi Senjata Pemusnah Massal di Sektor Jasa Keuangan", "LINTAS", "Berlaku", None,
     "https://ojk.go.id/id/regulasi/Pages/POJK-APU-PPT-dan-PPPSPM-di-SJK.aspx"),
    ("REG-013", "POJK", "17", 2023, "Penerapan Tata Kelola bagi Bank Umum", "BANK", "Berlaku", None,
     "https://ojk.go.id/id/regulasi/Pages/Penerapan-Tata-Kelola-Bagi-Bank-Umum.aspx"),
    ("REG-014", "POJK", "34/POJK.03", 2018, "Penilaian Kembali bagi Pihak Utama Lembaga Jasa Keuangan",
     "LINTAS", "Berlaku dengan perubahan", "REG-015",
     "https://ojk.go.id/id/regulasi/Pages/Penilaian-Kembali-Bagi-Pihak-Utama-Lembaga-Jasa-Keuangan.aspx"),
    ("REG-015", "POJK", "14/POJK.03", 2021,
     "Perubahan atas POJK 34/POJK.03/2018 tentang Penilaian Kembali bagi Pihak Utama Lembaga Jasa Keuangan",
     "LINTAS", "Berlaku", None,
     "https://www.ojk.go.id/id/regulasi/Pages/Penilaian-Kembali-bagi-Pihak-Utama-Lembaga-Jasa-Keuangan-.aspx"),
    ("REG-016", "POJK", "16", 2025,
     "Penilaian Kemampuan dan Kepatutan serta Penilaian Kembali bagi Pihak Utama di Sektor Inovasi "
     "Teknologi Sektor Keuangan dan Aset Keuangan Digital", "IAKD", "Berlaku", None,
     "https://ojk.go.id/id/berita-dan-kegiatan/siaran-pers/Pages/POJK-16-Tahun-2025-PKK-PKPU-IAKD.aspx"),
    ("REG-017", "POJK", "12/POJK.03", 2021, "Bank Umum", "BANK", "Berlaku", None,
     "https://ojk.go.id/id/regulasi/Pages/Bank-Umum.aspx"),
    ("REG-018", "POJK", "4/POJK.03", 2016, "Penilaian Tingkat Kesehatan Bank Umum", "BANK", "Berlaku", None,
     "https://www.ojk.go.id/id/kanal/perbankan/regulasi/peraturan-ojk/Pages/pojk-tentang-penilaian-tingkat-kesehatan-bank-umum.aspx"),
    ("REG-019", "POJK", "11/POJK.03", 2016, "Kewajiban Penyediaan Modal Minimum Bank Umum", "BANK",
     "Berlaku dengan perubahan", "REG-020",
     "https://ojk.go.id/id/regulasi/Pages/POJK-tentang-Kewajiban-Penyediaan-Modal-Minimum-Bank-Umum-.aspx"),
    ("REG-020", "POJK", "27", 2022,
     "Perubahan Kedua atas POJK 11/POJK.03/2016 tentang Kewajiban Penyediaan Modal Minimum Bank Umum",
     "BANK", "Berlaku", None,
     "https://ojk.go.id/id/regulasi/Pages/Perubahan-Kedua-Atas-Peraturan-Otoritas-Jasa-Keuangan-Nomor-11POJK.032016-Tentang-Kewajiban-Penyediaan-Modal-Minimum-Bank.aspx"),
    ("REG-021", "POJK", "32/POJK.03", 2018,
     "Batas Maksimum Pemberian Kredit dan Penyediaan Dana Besar bagi Bank Umum", "BANK",
     "Berlaku dengan perubahan", "REG-022",
     "https://ojk.go.id/id/regulasi/Pages/Batas-Maksimum-Pemberian-Kredit-dan-Penyediaan-Dana-Besar-Bagi-Bank-Umum.aspx"),
    ("REG-022", "POJK", "38/POJK.03", 2019,
     "Perubahan atas POJK 32/POJK.03/2018 tentang Batas Maksimum Pemberian Kredit dan Penyediaan Dana "
     "Besar bagi Bank Umum", "BANK", "Berlaku", None,
     "https://ojk.go.id/id/regulasi/Pages/Perubahan-Batas-Maksimum-Pemberian-Kredit-dan-Penyediaan-Dana-Besar-Bagi-Bank-Umum.aspx"),
    ("REG-023", "POJK", "40/POJK.03", 2019, "Penilaian Kualitas Aset Bank Umum", "BANK", "Berlaku", None,
     "https://www.ojk.go.id/id/regulasi/Documents/Pages/Penilaian-Kualitas-Aset-Bank-Umum/pojk%2040-2019.pdf"),
    ("REG-024", "POJK", "11/POJK.03", 2022, "Penyelenggaraan Teknologi Informasi oleh Bank Umum", "BANK",
     "Berlaku", None, "https://ojk.go.id/id/regulasi/Pages/Penyelenggaraan-Teknologi-Informasi-oleh-Bank-Umum.aspx"),
    ("REG-025", "POJK", "23", 2023,
     "Perizinan Usaha dan Kelembagaan Perusahaan Asuransi, Perusahaan Asuransi Syariah, Perusahaan "
     "Reasuransi, dan Perusahaan Reasuransi Syariah", "PPDP", "Berlaku", None,
     "https://ojk.go.id/id/regulasi/Pages/Perizinan-Usaha-dan-Kelembagaan-Perusahaan-Asuransi,-Asuransi-Syariah,-Reasuransi,-dan-Reasuransi-Syariah.aspx"),
    ("REG-026", "POJK", "27", 2023, "Penyelenggaraan Usaha Dana Pensiun", "PPDP", "Berlaku dengan perubahan",
     None, "https://ojk.go.id/id/regulasi/Pages/Penyelenggaraan-Usaha-Dana-Pensiun.aspx"),
    ("REG-027", "POJK", "11", 2025, "Penyelenggaraan Usaha Lembaga Penjamin", "PPDP", "Berlaku", None,
     "https://ojk.go.id/id/regulasi/Pages/POJK-11-Tahun-2025-Penyelenggaraan-Usaha-Lembaga-Penjamin.aspx"),
    ("REG-028", "POJK", "46", 2024,
     "Pengembangan dan Penguatan Perusahaan Pembiayaan, Perusahaan Pembiayaan Infrastruktur, dan "
     "Perusahaan Modal Ventura", "PVML", "Berlaku dengan perubahan", "REG-029",
     "https://ojk.go.id/id/regulasi/Pages/POJK-46-Tahun-2024-Pengembangan-dan-Penguatan-Perusahaan-Pembiayaan-Perusahaan-Pembiayaan-Infrastruktur-dan-PMV.aspx"),
    ("REG-029", "POJK", "35", 2025, "Perubahan atas POJK 46 Tahun 2024", "PVML", "Berlaku", None,
     "https://ojk.go.id/id/regulasi/Pages/POJK-35-Tahun-2025-Perubahan-POJK-46-Tahun-2024.aspx"),
    ("REG-030", "POJK", "39", 2024, "Pergadaian", "PVML", "Berlaku dengan perubahan", "REG-031",
     "https://ojk.go.id/id/regulasi/Pages/POJK-39-Tahun-2024-Pergadaian.aspx"),
    ("REG-031", "POJK", "29", 2025, "Perubahan atas POJK 39 Tahun 2024 tentang Pergadaian", "PVML", "Berlaku",
     None,
     "https://ojk.go.id/id/regulasi/Pages/POJK-29-Tahun-2025-Perubahan-atas-Peraturan-Otoritas-Jasa-Keuangan-Nomor-39-Tahun-2024-tentang-Pergadaian.aspx"),
    ("REG-032", "POJK", "40", 2024, "Layanan Pendanaan Bersama Berbasis Teknologi Informasi", "PVML",
     "Berlaku", None,
     "https://ojk.go.id/id/regulasi/Pages/POJK-40-Tahun-2024-Layanan-Pendanaan-Bersama-Berbasis-Teknologi-Informasi.aspx"),
    ("REG-033", "SEOJK", "19/SEOJK.06", 2025, "Penyelenggaraan Layanan Pendanaan Bersama Berbasis Teknologi Informasi",
     "PVML", "Berlaku", None,
     "https://www.ojk.go.id/id/regulasi/Documents/Pages/SEOJK-19-SEOJK06-2025-Penyelenggaraan-LPBBTI/FAQ%20SEOJK%2019-SEOJK06-2025%20Penyelenggaraan%20Layanan%20Pendanaan%20Bersama%20Berbasis%20Teknologi%20Informasi.pdf"),
    ("REG-034", "POJK", "3", 2024, "Penyelenggaraan Inovasi Teknologi Sektor Keuangan", "IAKD", "Berlaku", None,
     "https://ojk.go.id/id/regulasi/Pages/POJK-3-2024-Penyelenggaraan-Inovasi-Teknologi-Sektor-Keuangan.aspx"),
    ("REG-035", "POJK", "27", 2024, "Penyelenggaraan Perdagangan Aset Keuangan Digital Termasuk Aset Kripto",
     "IAKD", "Berlaku dengan perubahan", "REG-036",
     "https://ojk.go.id/id/berita-dan-kegiatan/siaran-pers/Pages/POJK-27-Tahun-2024-Penyelenggaraan-Perdagangan-Aset-Keuangan-Digital-Termasuk-Aset-Kripto-AKD-AK.aspx"),
    ("REG-036", "POJK", "23", 2025,
     "Perubahan atas POJK 27 Tahun 2024 tentang Penyelenggaraan Perdagangan Aset Keuangan Digital Termasuk Aset Kripto",
     "IAKD", "Berlaku", None,
     "https://ojk.go.id/id/regulasi/Documents/Pages/POJK-23-2025-Perubahan-POJK-27-Tahun-2024-tentang-Penyelenggaraan-Perdagangan-Aset-Keuangan-Digital-Termasuk-Aset-Kripto/Abstrak%20POJK%2023%20Tahun%202025%20Perubahan%20Atas%20Peraturan%20Otoritas%20Jasa%20Keuangan%20Nomor%2027%20Tahun%202024%20tentang%20Penyelenggaraan%20Perdagangan%20Aset%20Keuangan%20Digital%20Termasuk%20Aset%20Kripto.pdf"),
    ("REG-037", "POJK", "14", 2023, "Perdagangan Karbon melalui Bursa Karbon", "PM", "Berlaku", None,
     "https://pasal.id/en/peraturan/pojk/peraturan-ojk-no-14-tahun-2023"),
    ("REG-038", "SEOJK", "12/SEOJK.04", 2023, "Tata Cara Penyelenggaraan Perdagangan Karbon melalui Bursa Karbon",
     "PM", "Berlaku", None,
     "https://ojk.go.id/id/regulasi/Documents/Pages/Tata-Cara-Penyelenggaraan-Perdagangan-Karbon-Melalui-Bursa-Karbon-/FAQ%20SEOJK%2012%20-%2004%20-%202023.%20TATA%20CARA%20PENYELENGGARAAN%20PERDAGANGAN%20KARBON%20MELALUI%20BURSA%20KARBON%20(1)%20(1).pdf"),
    ("REG-039", "POJK", "31/POJK.04", 2015,
     "Keterbukaan atas Informasi atau Fakta Material oleh Emiten atau Perusahaan Publik", "PM", "Berlaku", None,
     "https://ojk.go.id/id/regulasi/Pages/POJK-tentang-Keterbukaan-Atas-Informasi-atau-Fakta-Material-oleh-Emiten-atau-Perusahaan-Publik.aspx"),
    ("REG-040", "POJK", "42/POJK.04", 2020, "Transaksi Afiliasi dan Transaksi Benturan Kepentingan", "PM",
     "Berlaku", None, "https://www.hukumonline.com/berita/a/syarat-dan-ketentuan-transaksi-afiliasi-bagi-perusahaan-terbuka-lt6793566b77185"),
    ("REG-041", "POJK", "51/POJK.03", 2017,
     "Penerapan Keuangan Berkelanjutan bagi Lembaga Jasa Keuangan, Emiten, dan Perusahaan Publik", "LINTAS",
     "Berlaku", None,
     "https://ojk.go.id/id/regulasi/Pages/Penerapan-Keuangan-Berkelanjutan-bagi-Lembaga-Jasa-Keuangan,-Emiten,-dan-Perusahaan-Publik.aspx"),
]

# Peta cakupan regulasi -> prefix jenis entitas
SEKTOR_PREFIX = {
    "BANK": ["BANK"], "PPDP": ["INS", "GUA", "PEN"], "PM": ["PM", "DER", "CARB"],
    "PVML": ["FIN", "VC", "MFI", "PAWN", "LPB"], "IAKD": ["ITSK", "CRY"], "BMKS": ["BMKS"],
}
ALL_PREFIX = [p for v in SEKTOR_PREFIX.values() for p in v]
REG_PREFIX_OVERRIDE = {
    "REG-025": ["INS"], "REG-026": ["PEN"], "REG-027": ["GUA"], "REG-028": ["FIN", "VC"],
    "REG-030": ["PAWN"], "REG-031": ["PAWN"], "REG-032": ["LPB"], "REG-033": ["LPB"], "REG-009": ["MFI"],
    "REG-034": ["ITSK"], "REG-035": ["CRY"], "REG-036": ["CRY"], "REG-037": ["CARB"], "REG-038": ["CARB"],
    "REG-039": ["PM"], "REG-040": ["PM"], "REG-005": ["PM", "DER"],
}

# Katalog kontrol CACM: (id_regulasi, area, nama, metrik, operator, ambang_sintetis, prefix berlaku, sumber_tabel)
KONTROL = [
    ("REG-019", "Permodalan", "Rasio KPMM di atas ambang pengujian", "rasio_kpmm_persen", ">=", 12.0,
     ["BANK"], "rasio_bank_triwulanan"),
    ("REG-023", "Kualitas Aset", "NPL gross di bawah ambang pengujian", "npl_gross_persen", "<=", 5.0,
     ["BANK"], "rasio_bank_triwulanan"),
    ("REG-018", "Rentabilitas", "BOPO di bawah ambang pengujian", "bopo_persen", "<=", 94.0,
     ["BANK"], "rasio_bank_triwulanan"),
    ("REG-018", "Likuiditas", "LCR di atas ambang pengujian", "lcr_persen", ">=", 100.0,
     ["BANK"], "rasio_bank_triwulanan"),
    ("REG-018", "Likuiditas", "NSFR di atas ambang pengujian", "nsfr_persen", ">=", 100.0,
     ["BANK"], "rasio_bank_triwulanan"),
    ("REG-021", "Konsentrasi", "Penyediaan dana ke pihak terkait di bawah ambang pengujian (persen modal)",
     "eksposur_pihak_terkait_persen_modal", "<=", 10.0, ["BANK"], "transaksi_pihak_terkait"),
    ("REG-025", "Permodalan", "Rasio solvabilitas (RBC) di atas ambang pengujian", "rasio_rbc_persen", ">=", 120.0,
     ["INS"], "rasio_asuransi_triwulanan"),
    ("REG-025", "Likuiditas", "Rasio likuiditas asuransi di atas ambang pengujian", "rasio_likuiditas_persen",
     ">=", 100.0, ["INS"], "rasio_asuransi_triwulanan"),
    ("REG-027", "Permodalan", "Gearing ratio penjaminan di bawah ambang pengujian", "gearing_ratio_kali", "<=",
     20.0, ["GUA"], "rasio_nonbank_triwulanan"),
    ("REG-026", "Pendanaan", "Rasio pendanaan dana pensiun di atas ambang pengujian", "rasio_pendanaan_persen",
     ">=", 80.0, ["PEN"], "rasio_nonbank_triwulanan"),
    ("REG-028", "Kualitas Aset", "NPF di bawah ambang pengujian", "npf_persen", "<=", 5.0, ["FIN", "VC"],
     "rasio_nonbank_triwulanan"),
    ("REG-028", "Permodalan", "Gearing ratio pembiayaan di bawah ambang pengujian", "gearing_ratio_kali", "<=",
     10.0, ["FIN", "VC"], "rasio_nonbank_triwulanan"),
    ("REG-030", "Kualitas Aset", "Rasio pinjaman gadai bermasalah di bawah ambang pengujian", "npf_persen", "<=",
     5.0, ["PAWN"], "rasio_nonbank_triwulanan"),
    ("REG-009", "Kualitas Aset", "Rasio pembiayaan bermasalah LKM di bawah ambang pengujian", "npf_persen", "<=",
     5.0, ["MFI"], "rasio_nonbank_triwulanan"),
    ("REG-032", "Kualitas Aset", "TWP90 di bawah ambang pengujian", "twp90_persen", "<=", 5.0, ["LPB"],
     "rasio_nonbank_triwulanan"),
    ("REG-032", "Permodalan", "Ekuitas di atas ambang pengujian", "ekuitas_rupiah", ">=", 1_000_000_000, ["LPB"],
     "laporan_keuangan_entitas"),
    ("REG-035", "Pelindungan Aset", "Aset kripto konsumen tersimpan di kustodian di atas ambang pengujian",
     "porsi_aset_di_kustodian_persen", ">=", 65.0, ["CRY"], "indikator_pasar_iakd_triwulanan"),
    ("REG-034", "Operasional", "Insiden layanan ITSK di bawah ambang pengujian per triwulan",
     "jumlah_insiden", "<=", 3, ["ITSK"], "insiden_ti_siber"),
    ("REG-037", "Pasar", "Unit karbon tidak diperdagangkan ganda (double counting)", "jumlah_double_counting",
     "<=", 0, ["CARB"], "indikator_pasar_iakd_triwulanan"),
    ("REG-005", "Permodalan", "MKBD perusahaan efek di atas ambang pengujian", "mkbd_rupiah", ">=",
     25_000_000_000, ["PM"], "indikator_pasar_iakd_triwulanan"),
    ("REG-039", "Keterbukaan", "Keterbukaan informasi material tepat waktu", "jumlah_keterbukaan_terlambat",
     "<=", 0, ["PM"], "keterbukaan_informasi"),
    ("REG-040", "Transaksi Afiliasi", "Transaksi afiliasi material telah diungkapkan", "jumlah_afiliasi_tanpa_ungkap",
     "<=", 0, ["PM"], "transaksi_pihak_terkait"),
    ("REG-013", "Tata Kelola", "Tidak ada rangkap jabatan direksi pada LJK lain", "jumlah_rangkap_direksi", "<=", 0,
     ["BANK"], "pengurus_entitas"),
    ("REG-013", "Tata Kelola", "Komposisi komisaris independen memadai (porsi pengujian)",
     "porsi_komisaris_independen_persen", ">=", 50.0, ["BANK"], "pengurus_entitas"),
    ("REG-014", "Tata Kelola", "Seluruh pihak utama aktif telah lulus penilaian kemampuan dan kepatutan",
     "jumlah_pihak_utama_tanpa_lulus", "<=", 0, ALL_PREFIX, "penilaian_kemampuan_kepatutan"),
    ("REG-010", "Konglomerasi", "Transaksi intra-grup konglomerasi disetujui organ berwenang",
     "jumlah_intragrup_tanpa_persetujuan", "<=", 0, ALL_PREFIX, "transaksi_pihak_terkait"),
    ("REG-012", "APU PPT", "Kelengkapan CDD nasabah di atas ambang pengujian", "cdd_lengkap_persen", ">=", 90.0,
     ALL_PREFIX, "pelaporan_apu_ppt"),
    ("REG-012", "APU PPT", "LTKM disampaikan tepat waktu", "jumlah_ltkm_terlambat", "<=", 0, ALL_PREFIX,
     "pelaporan_apu_ppt"),
    ("REG-011", "Pelindungan Konsumen", "Pengaduan selesai dalam batas waktu (porsi pengujian)",
     "pengaduan_tepat_waktu_persen", ">=", 90.0, ALL_PREFIX, "pengaduan_konsumen"),
    ("REG-024", "TI dan Siber", "Insiden siber dilaporkan dalam batas waktu pengujian (jam)",
     "maks_jam_pelaporan_insiden", "<=", 24, ["BANK"], "insiden_ti_siber"),
    ("REG-008", "Data Pribadi", "Tidak ada insiden kebocoran data pribadi", "jumlah_kebocoran_data", "<=", 0,
     ALL_PREFIX, "insiden_ti_siber"),
    ("REG-041", "Keuangan Berkelanjutan", "Laporan keberlanjutan tahunan disampaikan", "laporan_keberlanjutan_ada",
     ">=", 1, ["BANK", "INS", "PM", "FIN"], "keterbukaan_informasi"),
]

FIRST_M = ["Adi", "Agus", "Ahmad", "Andi", "Arief", "Bambang", "Bayu", "Budi", "Dedi", "Dimas", "Eko", "Fajar",
           "Fikri", "Gilang", "Hadi", "Hendra", "Ilham", "Indra", "Joko", "Kurnia", "Lukman", "Made", "Nugroho",
           "Prasetyo", "Putu", "Rahmat", "Reza", "Rizky", "Setiawan", "Taufik", "Teguh", "Wahyu", "Yudi", "Yusuf",
           "Zainal", "Bagus", "Galih", "Haris", "Irfan", "Kevin"]
FIRST_F = ["Ayu", "Citra", "Dewi", "Dian", "Eka", "Fitri", "Intan", "Kartika", "Lestari", "Maya", "Nadia", "Nur",
           "Putri", "Ratna", "Rina", "Sari", "Siti", "Tari", "Wulan", "Yuni", "Anisa", "Bunga", "Diah", "Indah",
           "Laras", "Mega", "Novi", "Rani", "Sekar", "Vina"]
LAST = ["Hidayat", "Saputra", "Wijaya", "Kusuma", "Santoso", "Pratama", "Nugraha", "Siregar", "Nasution",
        "Simanjuntak", "Harahap", "Lubis", "Wibowo", "Gunawan", "Halim", "Susanto", "Utomo", "Hakim", "Rahman",
        "Firmansyah", "Ramadhan", "Purnomo", "Hartono", "Suharto", "Permana", "Setiadi", "Mahendra", "Anggraini",
        "Lestari", "Maharani", "Puspita", "Salim", "Tanjung", "Sitompul", "Manurung", "Pohan", "Sembiring",
        "Ginting", "Tarigan", "Putra"]
KOTA = [("71", "Jakarta"), ("73", "Surabaya"), ("73", "Bandung"), ("12", "Medan"), ("33", "Semarang"),
        ("34", "Yogyakarta"), ("51", "Denpasar"), ("73", "Makassar"), ("16", "Palembang"), ("36", "Tangerang")]

# ---------------------------------------------------------------- DDL
DDL = f"""
CREATE TABLE periode_triwulan (
  id_triwulan TEXT PRIMARY KEY CHECK(id_triwulan GLOB 'TW-[0-9][0-9][0-9][0-9]-[1-4]'),
  tahun INTEGER NOT NULL, triwulan INTEGER NOT NULL CHECK(triwulan BETWEEN 1 AND 4),
  tanggal_mulai TEXT NOT NULL, tanggal_selesai TEXT NOT NULL, id_periode_penilaian TEXT,
  FOREIGN KEY(id_periode_penilaian) REFERENCES periode_penilaian(id_periode));

CREATE TABLE master_pihak_terkait (
  id_pihak TEXT PRIMARY KEY {id_check('id_pihak', 'PHK', 3)},
  nama_pihak TEXT NOT NULL,
  jenis_pihak TEXT NOT NULL CHECK(jenis_pihak IN ('Pemerintah Pusat','Pemerintah Daerah','Perusahaan Induk Non-LJK',
    'Korporasi Non-Keuangan','Investor Institusi Asing','Masyarakat (Publik)','Koperasi')),
  negara_domisili TEXT NOT NULL, sektor_usaha TEXT, npwp TEXT CHECK(npwp IS NULL OR (length(npwp)=16 AND npwp GLOB '99*')),
  tanggal_pendirian TEXT, keterangan TEXT);

CREATE TABLE master_orang (
  id_orang TEXT PRIMARY KEY {id_check('id_orang', 'ORG', 5)},
  nik TEXT NOT NULL UNIQUE CHECK(length(nik)=16 AND nik GLOB '99[0-9]*'),
  nama_lengkap TEXT NOT NULL, jenis_kelamin TEXT NOT NULL CHECK(jenis_kelamin IN ('L','P')),
  tanggal_lahir TEXT NOT NULL, kewarganegaraan TEXT NOT NULL, kota_domisili TEXT NOT NULL,
  pendidikan_terakhir TEXT, status_daftar_hitam INTEGER NOT NULL DEFAULT 0 CHECK(status_daftar_hitam IN (0,1)));

CREATE TABLE hubungan_keluarga (
  id_hubungan TEXT PRIMARY KEY {id_check('id_hubungan', 'HKL', 4)},
  id_orang_1 TEXT NOT NULL, id_orang_2 TEXT NOT NULL,
  jenis_hubungan TEXT NOT NULL CHECK(jenis_hubungan IN ('Suami/Istri','Orang Tua-Anak','Saudara Kandung','Mertua-Menantu','Ipar')),
  derajat INTEGER NOT NULL CHECK(derajat IN (1,2)),
  FOREIGN KEY(id_orang_1) REFERENCES master_orang(id_orang), FOREIGN KEY(id_orang_2) REFERENCES master_orang(id_orang),
  CHECK(id_orang_1 <> id_orang_2));

CREATE TABLE master_konglomerasi_keuangan (
  id_konglomerasi TEXT PRIMARY KEY {id_check('id_konglomerasi', 'KGL', 3)},
  nama_konglomerasi TEXT NOT NULL,
  id_entitas_utama TEXT NOT NULL, id_pihak_pengendali TEXT NOT NULL,
  kategori_pengendali TEXT NOT NULL CHECK(kategori_pengendali IN ('Pemerintah','Swasta Nasional','Asing','Campuran')),
  jenis_struktur TEXT NOT NULL CHECK(jenis_struktur IN ('Vertikal','Horizontal','Campuran')),
  status_pikk TEXT NOT NULL CHECK(status_pikk IN ('PIKK Ditetapkan','Dalam Proses Pembentukan PIKK','Belum Diwajibkan')),
  tanggal_penetapan TEXT NOT NULL, id_satker_koordinator TEXT NOT NULL, keterangan TEXT,
  FOREIGN KEY(id_entitas_utama) REFERENCES master_entitas(id_entitas),
  FOREIGN KEY(id_pihak_pengendali) REFERENCES master_pihak_terkait(id_pihak),
  FOREIGN KEY(id_satker_koordinator) REFERENCES satker(id_satker));

CREATE TABLE anggota_konglomerasi (
  id_anggota TEXT PRIMARY KEY {id_check('id_anggota', 'AKG', 4)},
  id_konglomerasi TEXT NOT NULL, id_entitas TEXT NOT NULL,
  peran TEXT NOT NULL CHECK(peran IN ('Entitas Utama','Anggota')),
  persentase_kepemilikan_grup REAL CHECK(persentase_kepemilikan_grup BETWEEN 0 AND 100),
  tanggal_masuk TEXT NOT NULL, tanggal_keluar TEXT,
  UNIQUE(id_konglomerasi,id_entitas),
  FOREIGN KEY(id_konglomerasi) REFERENCES master_konglomerasi_keuangan(id_konglomerasi),
  FOREIGN KEY(id_entitas) REFERENCES master_entitas(id_entitas));

CREATE TABLE profil_entitas (
  id_entitas TEXT PRIMARY KEY,
  nama_lembaga_nyata INTEGER NOT NULL CHECK(nama_lembaga_nyata IN (0,1)),
  kategori_kepemilikan TEXT CHECK(kategori_kepemilikan IS NULL OR kategori_kepemilikan IN
    ('BUMN','BUMD/BPD','Swasta Nasional','Asing','Campuran','Koperasi')),
  kelompok_bank_kbmi TEXT CHECK(kelompok_bank_kbmi IS NULL OR kelompok_bank_kbmi IN ('KBMI 1','KBMI 2','KBMI 3','KBMI 4')),
  model_bisnis TEXT, punya_unit_usaha_syariah INTEGER CHECK(punya_unit_usaha_syariah IN (0,1)),
  status_perusahaan_terbuka INTEGER CHECK(status_perusahaan_terbuka IN (0,1)), kode_saham_sintetis TEXT,
  id_konglomerasi TEXT, peran_konglomerasi TEXT,
  modal_disetor_rupiah INTEGER CHECK(modal_disetor_rupiah IS NULL OR modal_disetor_rupiah>0),
  provinsi_kantor_pusat TEXT, jumlah_kantor INTEGER, jumlah_pegawai INTEGER,
  tanggal_nonaktif TEXT, alasan_nonaktif TEXT, catatan TEXT,
  FOREIGN KEY(id_entitas) REFERENCES master_entitas(id_entitas),
  FOREIGN KEY(id_konglomerasi) REFERENCES master_konglomerasi_keuangan(id_konglomerasi));

CREATE TABLE kepemilikan_saham (
  id_kepemilikan TEXT PRIMARY KEY {id_check('id_kepemilikan', 'KPS', 5)},
  id_entitas_dimiliki TEXT, id_pihak_dimiliki TEXT,
  jenis_pemilik TEXT NOT NULL CHECK(jenis_pemilik IN ('Orang','Pihak','Entitas LJK')),
  id_orang_pemilik TEXT, id_pihak_pemilik TEXT, id_entitas_pemilik TEXT,
  persentase REAL NOT NULL CHECK(persentase > 0 AND persentase <= 100),
  status_pengendali TEXT NOT NULL CHECK(status_pengendali IN ('PSP','Non-PSP','Publik')),
  tanggal_efektif TEXT NOT NULL, tanggal_berakhir TEXT,
  FOREIGN KEY(id_entitas_dimiliki) REFERENCES master_entitas(id_entitas),
  FOREIGN KEY(id_pihak_dimiliki) REFERENCES master_pihak_terkait(id_pihak),
  FOREIGN KEY(id_orang_pemilik) REFERENCES master_orang(id_orang),
  FOREIGN KEY(id_pihak_pemilik) REFERENCES master_pihak_terkait(id_pihak),
  FOREIGN KEY(id_entitas_pemilik) REFERENCES master_entitas(id_entitas),
  CHECK((id_entitas_dimiliki IS NULL) <> (id_pihak_dimiliki IS NULL)),
  CHECK((jenis_pemilik='Orang' AND id_orang_pemilik IS NOT NULL AND id_pihak_pemilik IS NULL AND id_entitas_pemilik IS NULL)
     OR (jenis_pemilik='Pihak' AND id_pihak_pemilik IS NOT NULL AND id_orang_pemilik IS NULL AND id_entitas_pemilik IS NULL)
     OR (jenis_pemilik='Entitas LJK' AND id_entitas_pemilik IS NOT NULL AND id_orang_pemilik IS NULL AND id_pihak_pemilik IS NULL)));

CREATE TABLE master_regulasi (
  id_regulasi TEXT PRIMARY KEY {id_check('id_regulasi', 'REG', 3)},
  jenis_regulasi TEXT NOT NULL CHECK(jenis_regulasi IN ('UU','POJK','SEOJK')),
  nomor TEXT NOT NULL, tahun INTEGER NOT NULL, judul TEXT NOT NULL,
  cakupan_sektor TEXT NOT NULL, lembaga_penerbit TEXT NOT NULL,
  status_berlaku TEXT NOT NULL, id_regulasi_pengubah TEXT, url_sumber TEXT,
  catatan_verifikasi TEXT NOT NULL,
  FOREIGN KEY(id_regulasi_pengubah) REFERENCES master_regulasi(id_regulasi));

CREATE TABLE regulasi_jenis_entitas (
  id_regulasi TEXT NOT NULL, id_jenis_entitas TEXT NOT NULL,
  PRIMARY KEY(id_regulasi,id_jenis_entitas),
  FOREIGN KEY(id_regulasi) REFERENCES master_regulasi(id_regulasi),
  FOREIGN KEY(id_jenis_entitas) REFERENCES master_jenis_entitas(id_jenis_entitas));

CREATE TABLE kontrol_kepatuhan (
  id_kontrol TEXT PRIMARY KEY {id_check('id_kontrol', 'KTR', 3)},
  id_regulasi TEXT NOT NULL, area_kontrol TEXT NOT NULL, nama_kontrol TEXT NOT NULL,
  metrik TEXT NOT NULL, operator TEXT NOT NULL CHECK(operator IN ('>=','<=')),
  ambang_pengujian REAL NOT NULL, frekuensi TEXT NOT NULL, berlaku_untuk TEXT NOT NULL,
  tabel_sumber TEXT NOT NULL,
  catatan TEXT NOT NULL DEFAULT 'Ambang adalah parameter pengujian sintetis, bukan ambang regulasi.',
  FOREIGN KEY(id_regulasi) REFERENCES master_regulasi(id_regulasi));

CREATE TABLE pengurus_entitas (
  id_pengurus TEXT PRIMARY KEY {id_check('id_pengurus', 'PGR', 5)},
  id_entitas TEXT NOT NULL, id_orang TEXT NOT NULL,
  organ TEXT NOT NULL CHECK(organ IN ('Direksi','Dewan Komisaris','Dewan Pengawas Syariah')),
  jabatan TEXT NOT NULL, independen INTEGER NOT NULL DEFAULT 0 CHECK(independen IN (0,1)),
  tanggal_mulai TEXT NOT NULL, tanggal_akhir TEXT,
  status_jabatan TEXT NOT NULL CHECK(status_jabatan IN ('Aktif','Berakhir','Diberhentikan','Mengundurkan Diri')),
  FOREIGN KEY(id_entitas) REFERENCES master_entitas(id_entitas),
  FOREIGN KEY(id_orang) REFERENCES master_orang(id_orang));

CREATE TABLE penilaian_kemampuan_kepatutan (
  id_penilaian TEXT PRIMARY KEY {id_check('id_penilaian', 'FPT', 5)},
  id_orang TEXT NOT NULL, id_entitas TEXT NOT NULL,
  jenis_penilaian TEXT NOT NULL CHECK(jenis_penilaian IN ('Penilaian Kemampuan dan Kepatutan','Penilaian Kembali')),
  jabatan_diajukan TEXT NOT NULL, tanggal_pengajuan TEXT NOT NULL, tanggal_keputusan TEXT,
  hasil TEXT NOT NULL CHECK(hasil IN ('Disetujui','Tidak Disetujui','Dalam Proses','Dikembalikan')),
  predikat TEXT CHECK(predikat IS NULL OR predikat IN ('Lulus','Tidak Lulus')),
  id_regulasi TEXT, id_penilai TEXT NOT NULL,
  FOREIGN KEY(id_orang) REFERENCES master_orang(id_orang),
  FOREIGN KEY(id_entitas) REFERENCES master_entitas(id_entitas),
  FOREIGN KEY(id_regulasi) REFERENCES master_regulasi(id_regulasi),
  FOREIGN KEY(id_penilai) REFERENCES sdm_auditor(id_auditor));

CREATE TABLE laporan_keuangan_entitas (
  id_laporan_keuangan TEXT PRIMARY KEY {id_check('id_laporan_keuangan', 'LKE', 5)},
  id_entitas TEXT NOT NULL, id_triwulan TEXT NOT NULL,
  total_aset_rupiah INTEGER NOT NULL CHECK(total_aset_rupiah>=0), total_liabilitas_rupiah INTEGER NOT NULL,
  ekuitas_rupiah INTEGER NOT NULL, pendapatan_rupiah INTEGER NOT NULL, beban_rupiah INTEGER NOT NULL,
  laba_bersih_rupiah INTEGER NOT NULL, kas_setara_kas_rupiah INTEGER NOT NULL,
  tanggal_penyampaian TEXT NOT NULL, status_audit TEXT NOT NULL CHECK(status_audit IN ('Unaudited','Audited')),
  UNIQUE(id_entitas,id_triwulan),
  FOREIGN KEY(id_entitas) REFERENCES master_entitas(id_entitas),
  FOREIGN KEY(id_triwulan) REFERENCES periode_triwulan(id_triwulan));

CREATE TABLE rasio_bank_triwulanan (
  id_rasio_bank TEXT PRIMARY KEY {id_check('id_rasio_bank', 'RBK', 5)},
  id_entitas TEXT NOT NULL, id_triwulan TEXT NOT NULL,
  rasio_kpmm_persen REAL, npl_gross_persen REAL, npl_net_persen REAL, ldr_fdr_persen REAL,
  roa_persen REAL, roe_persen REAL, nim_nom_persen REAL, bopo_persen REAL, lcr_persen REAL, nsfr_persen REAL,
  casa_persen REAL, dana_pihak_ketiga_rupiah INTEGER, kredit_pembiayaan_rupiah INTEGER, ckpn_rupiah INTEGER,
  UNIQUE(id_entitas,id_triwulan),
  FOREIGN KEY(id_entitas) REFERENCES master_entitas(id_entitas),
  FOREIGN KEY(id_triwulan) REFERENCES periode_triwulan(id_triwulan));

CREATE TABLE rasio_asuransi_triwulanan (
  id_rasio_asuransi TEXT PRIMARY KEY {id_check('id_rasio_asuransi', 'RAS', 5)},
  id_entitas TEXT NOT NULL, id_triwulan TEXT NOT NULL, lini_usaha TEXT NOT NULL,
  rasio_rbc_persen REAL, rasio_likuiditas_persen REAL, rasio_klaim_persen REAL,
  premi_bruto_rupiah INTEGER, klaim_bruto_rupiah INTEGER, cadangan_teknis_rupiah INTEGER, investasi_rupiah INTEGER,
  UNIQUE(id_entitas,id_triwulan),
  FOREIGN KEY(id_entitas) REFERENCES master_entitas(id_entitas),
  FOREIGN KEY(id_triwulan) REFERENCES periode_triwulan(id_triwulan));

CREATE TABLE rasio_nonbank_triwulanan (
  id_rasio_nonbank TEXT PRIMARY KEY {id_check('id_rasio_nonbank', 'RNB', 5)},
  id_entitas TEXT NOT NULL, id_triwulan TEXT NOT NULL,
  npf_persen REAL, gearing_ratio_kali REAL, twp90_persen REAL, tkb90_persen REAL, rasio_pendanaan_persen REAL,
  rasio_klaim_persen REAL, outstanding_pembiayaan_rupiah INTEGER, jumlah_debitur_peserta INTEGER,
  UNIQUE(id_entitas,id_triwulan),
  FOREIGN KEY(id_entitas) REFERENCES master_entitas(id_entitas),
  FOREIGN KEY(id_triwulan) REFERENCES periode_triwulan(id_triwulan));

CREATE TABLE indikator_pasar_iakd_triwulanan (
  id_indikator TEXT PRIMARY KEY {id_check('id_indikator', 'IPI', 5)},
  id_entitas TEXT NOT NULL, id_triwulan TEXT NOT NULL,
  mkbd_rupiah INTEGER, nilai_transaksi_rupiah INTEGER, jumlah_nasabah_pengguna INTEGER,
  porsi_aset_di_kustodian_persen REAL, volume_unit_karbon_ton INTEGER, jumlah_double_counting INTEGER,
  kapitalisasi_pasar_rupiah INTEGER,
  UNIQUE(id_entitas,id_triwulan),
  FOREIGN KEY(id_entitas) REFERENCES master_entitas(id_entitas),
  FOREIGN KEY(id_triwulan) REFERENCES periode_triwulan(id_triwulan));

CREATE TABLE tingkat_kesehatan_entitas (
  id_tingkat_kesehatan TEXT PRIMARY KEY {id_check('id_tingkat_kesehatan', 'TKS', 4)},
  id_entitas TEXT NOT NULL, id_triwulan TEXT NOT NULL,
  peringkat_komposit INTEGER NOT NULL CHECK(peringkat_komposit BETWEEN 1 AND 5),
  peringkat_profil_risiko INTEGER CHECK(peringkat_profil_risiko BETWEEN 1 AND 5),
  peringkat_tata_kelola INTEGER CHECK(peringkat_tata_kelola BETWEEN 1 AND 5),
  peringkat_rentabilitas INTEGER CHECK(peringkat_rentabilitas BETWEEN 1 AND 5),
  peringkat_permodalan INTEGER CHECK(peringkat_permodalan BETWEEN 1 AND 5),
  status_pengawasan TEXT NOT NULL CHECK(status_pengawasan IN ('Normal','Pengawasan Intensif','Pengawasan Khusus')),
  id_penilai TEXT NOT NULL, catatan TEXT,
  UNIQUE(id_entitas,id_triwulan),
  FOREIGN KEY(id_entitas) REFERENCES master_entitas(id_entitas),
  FOREIGN KEY(id_triwulan) REFERENCES periode_triwulan(id_triwulan),
  FOREIGN KEY(id_penilai) REFERENCES sdm_auditor(id_auditor));

CREATE TABLE transaksi_pihak_terkait (
  id_transaksi_terkait TEXT PRIMARY KEY {id_check('id_transaksi_terkait', 'TPT', 5)},
  id_entitas TEXT NOT NULL, tanggal_transaksi TEXT NOT NULL,
  jenis_pihak_lawan TEXT NOT NULL CHECK(jenis_pihak_lawan IN ('Entitas LJK','Pihak','Orang')),
  id_entitas_lawan TEXT, id_pihak_lawan TEXT, id_orang_lawan TEXT,
  hubungan TEXT NOT NULL CHECK(hubungan IN ('Sesama Anggota Konglomerasi','Pemegang Saham','Pengurus',
    'Keluarga Pengurus','Perusahaan Terafiliasi')),
  jenis_transaksi TEXT NOT NULL, nilai_rupiah INTEGER NOT NULL CHECK(nilai_rupiah>0),
  persen_dari_modal REAL, disetujui_komisaris INTEGER NOT NULL CHECK(disetujui_komisaris IN (0,1)),
  diungkapkan_publik INTEGER CHECK(diungkapkan_publik IS NULL OR diungkapkan_publik IN (0,1)),
  syarat_wajar INTEGER NOT NULL CHECK(syarat_wajar IN (0,1)), id_konglomerasi TEXT,
  FOREIGN KEY(id_entitas) REFERENCES master_entitas(id_entitas),
  FOREIGN KEY(id_entitas_lawan) REFERENCES master_entitas(id_entitas),
  FOREIGN KEY(id_pihak_lawan) REFERENCES master_pihak_terkait(id_pihak),
  FOREIGN KEY(id_orang_lawan) REFERENCES master_orang(id_orang),
  FOREIGN KEY(id_konglomerasi) REFERENCES master_konglomerasi_keuangan(id_konglomerasi));

CREATE TABLE keterbukaan_informasi (
  id_keterbukaan TEXT PRIMARY KEY {id_check('id_keterbukaan', 'KTI', 5)},
  id_entitas TEXT NOT NULL, jenis_informasi TEXT NOT NULL,
  tanggal_kejadian TEXT NOT NULL, tanggal_publikasi TEXT,
  hari_kerja_keterlambatan INTEGER, status TEXT NOT NULL CHECK(status IN ('Tepat Waktu','Terlambat','Belum Disampaikan')),
  id_regulasi TEXT,
  FOREIGN KEY(id_entitas) REFERENCES master_entitas(id_entitas),
  FOREIGN KEY(id_regulasi) REFERENCES master_regulasi(id_regulasi));

CREATE TABLE pelaporan_apu_ppt (
  id_laporan_apu TEXT PRIMARY KEY {id_check('id_laporan_apu', 'APU', 5)},
  id_entitas TEXT NOT NULL, bulan_laporan TEXT NOT NULL CHECK(bulan_laporan GLOB '[0-9][0-9][0-9][0-9]-[0-1][0-9]'),
  jumlah_nasabah_baru INTEGER NOT NULL, jumlah_nasabah_risiko_tinggi INTEGER NOT NULL,
  cdd_lengkap_persen REAL NOT NULL, jumlah_ltkm INTEGER NOT NULL, jumlah_ltkm_terlambat INTEGER NOT NULL,
  jumlah_ltkt INTEGER NOT NULL, jumlah_kecocokan_daftar_terduga INTEGER NOT NULL,
  tanggal_penyampaian TEXT NOT NULL,
  UNIQUE(id_entitas,bulan_laporan),
  FOREIGN KEY(id_entitas) REFERENCES master_entitas(id_entitas));

CREATE TABLE insiden_ti_siber (
  id_insiden TEXT PRIMARY KEY {id_check('id_insiden', 'ITI', 4)},
  id_entitas TEXT NOT NULL, waktu_kejadian TEXT NOT NULL, waktu_pelaporan_ojk TEXT,
  jam_ke_pelaporan REAL, kategori_insiden TEXT NOT NULL, tingkat_dampak TEXT NOT NULL CHECK(tingkat_dampak IN ('Rendah','Sedang','Tinggi','Kritis')),
  durasi_gangguan_menit INTEGER, jumlah_nasabah_terdampak INTEGER, melibatkan_data_pribadi INTEGER NOT NULL CHECK(melibatkan_data_pribadi IN (0,1)),
  status_penanganan TEXT NOT NULL CHECK(status_penanganan IN ('Terbuka','Dalam Penanganan','Selesai')),
  FOREIGN KEY(id_entitas) REFERENCES master_entitas(id_entitas));

CREATE TABLE sanksi_administratif (
  id_sanksi TEXT PRIMARY KEY {id_check('id_sanksi', 'SNK', 4)},
  id_entitas TEXT NOT NULL, id_regulasi TEXT NOT NULL, id_temuan_entitas TEXT, id_orang TEXT,
  jenis_sanksi TEXT NOT NULL CHECK(jenis_sanksi IN ('Peringatan Tertulis','Denda Administratif','Pembatasan Kegiatan Usaha',
    'Pembekuan Kegiatan Usaha','Pencabutan Izin Usaha','Larangan sebagai Pihak Utama')),
  pokok_pelanggaran TEXT NOT NULL, tanggal_sanksi TEXT NOT NULL, nilai_denda_rupiah INTEGER,
  status_sanksi TEXT NOT NULL CHECK(status_sanksi IN ('Aktif','Dipenuhi','Dalam Keberatan','Dicabut')),
  tanggal_pemenuhan TEXT,
  FOREIGN KEY(id_entitas) REFERENCES master_entitas(id_entitas),
  FOREIGN KEY(id_regulasi) REFERENCES master_regulasi(id_regulasi),
  FOREIGN KEY(id_temuan_entitas,id_entitas) REFERENCES temuan_entitas(id_temuan_entitas,id_entitas),
  FOREIGN KEY(id_orang) REFERENCES master_orang(id_orang));

CREATE TABLE hasil_uji_kontrol (
  id_hasil_uji TEXT PRIMARY KEY {id_check('id_hasil_uji', 'UJI', 6)},
  id_kontrol TEXT NOT NULL, id_entitas TEXT NOT NULL, id_triwulan TEXT NOT NULL,
  nilai_aktual REAL, hasil TEXT NOT NULL CHECK(hasil IN ('Patuh','Tidak Patuh','Data Tidak Tersedia')),
  tanggal_uji TEXT NOT NULL, id_sanksi TEXT,
  UNIQUE(id_kontrol,id_entitas,id_triwulan),
  FOREIGN KEY(id_kontrol) REFERENCES kontrol_kepatuhan(id_kontrol),
  FOREIGN KEY(id_entitas) REFERENCES master_entitas(id_entitas),
  FOREIGN KEY(id_triwulan) REFERENCES periode_triwulan(id_triwulan),
  FOREIGN KEY(id_sanksi) REFERENCES sanksi_administratif(id_sanksi));

CREATE TABLE kunci_anomali_sintetis (
  id_anomali TEXT PRIMARY KEY {id_check('id_anomali', 'ANM', 3)},
  kode_pola TEXT NOT NULL, deskripsi_pola TEXT NOT NULL, tabel_terkait TEXT NOT NULL,
  id_entitas TEXT, id_referensi TEXT, catatan TEXT,
  FOREIGN KEY(id_entitas) REFERENCES master_entitas(id_entitas));
"""

VIEWS = """
CREATE VIEW v_struktur_konglomerasi AS
SELECT k.id_konglomerasi, k.nama_konglomerasi, k.kategori_pengendali, k.jenis_struktur, k.status_pikk,
       p.nama_pihak AS nama_pengendali, a.id_entitas, e.nama_entitas, a.peran, j.prefix_entitas, s.kode_sektor,
       e.prinsip_operasi, pr.kategori_kepemilikan, a.persentase_kepemilikan_grup
FROM master_konglomerasi_keuangan k
JOIN master_pihak_terkait p ON p.id_pihak = k.id_pihak_pengendali
JOIN anggota_konglomerasi a ON a.id_konglomerasi = k.id_konglomerasi AND a.tanggal_keluar IS NULL
JOIN master_entitas e ON e.id_entitas = a.id_entitas
JOIN master_jenis_entitas j ON j.id_jenis_entitas = e.id_jenis_entitas
JOIN master_sektor s ON s.id_sektor = j.id_sektor
LEFT JOIN profil_entitas pr ON pr.id_entitas = e.id_entitas;

CREATE VIEW v_pengurus_aktif AS
SELECT g.id_pengurus, g.id_entitas, e.nama_entitas, j.prefix_entitas, g.organ, g.jabatan, g.independen,
       g.tanggal_mulai, o.id_orang, o.nama_lengkap, o.nik
FROM pengurus_entitas g
JOIN master_orang o ON o.id_orang = g.id_orang
JOIN master_entitas e ON e.id_entitas = g.id_entitas
JOIN master_jenis_entitas j ON j.id_jenis_entitas = e.id_jenis_entitas
WHERE g.status_jabatan = 'Aktif';

CREATE VIEW v_rangkap_jabatan AS
SELECT o.id_orang, o.nama_lengkap, COUNT(DISTINCT g.id_entitas) AS jumlah_entitas,
       SUM(g.organ = 'Direksi') AS jumlah_jabatan_direksi,
       GROUP_CONCAT(g.id_entitas || ':' || g.jabatan, '; ') AS daftar_jabatan
FROM pengurus_entitas g JOIN master_orang o ON o.id_orang = g.id_orang
WHERE g.status_jabatan = 'Aktif'
GROUP BY o.id_orang, o.nama_lengkap
HAVING COUNT(DISTINCT g.id_entitas) > 1;

CREATE VIEW v_pemegang_saham_pengendali AS
SELECT ks.id_entitas_dimiliki AS id_entitas, e.nama_entitas, ks.jenis_pemilik,
       COALESCE(o.nama_lengkap, p.nama_pihak, ep.nama_entitas) AS nama_pemilik,
       COALESCE(ks.id_orang_pemilik, ks.id_pihak_pemilik, ks.id_entitas_pemilik) AS id_pemilik,
       ks.persentase, ks.status_pengendali
FROM kepemilikan_saham ks
JOIN master_entitas e ON e.id_entitas = ks.id_entitas_dimiliki
LEFT JOIN master_orang o ON o.id_orang = ks.id_orang_pemilik
LEFT JOIN master_pihak_terkait p ON p.id_pihak = ks.id_pihak_pemilik
LEFT JOIN master_entitas ep ON ep.id_entitas = ks.id_entitas_pemilik
WHERE ks.tanggal_berakhir IS NULL;

CREATE VIEW v_profil_360_entitas AS
WITH lk AS (SELECT id_entitas, total_aset_rupiah, ekuitas_rupiah, laba_bersih_rupiah FROM laporan_keuangan_entitas WHERE id_triwulan='TW-2026-3'),
tk AS (SELECT id_entitas, peringkat_komposit, status_pengawasan FROM tingkat_kesehatan_entitas WHERE id_triwulan='TW-2026-2'),
adu AS (SELECT id_entitas, COUNT(*) AS jumlah_pengaduan, SUM(status_pengaduan<>'Selesai') AS pengaduan_belum_selesai FROM pengaduan_konsumen GROUP BY id_entitas),
tm AS (SELECT id_entitas, SUM(status_temuan='Terbuka') AS temuan_terbuka FROM temuan_entitas GROUP BY id_entitas),
sk AS (SELECT id_entitas, COUNT(*) AS jumlah_sanksi, SUM(status_sanksi='Aktif') AS sanksi_aktif, SUM(COALESCE(nilai_denda_rupiah,0)) AS total_denda_rupiah FROM sanksi_administratif GROUP BY id_entitas),
uk AS (SELECT id_entitas, SUM(hasil='Tidak Patuh') AS kontrol_tidak_patuh FROM hasil_uji_kontrol WHERE id_triwulan='TW-2026-3' GROUP BY id_entitas),
it AS (SELECT id_entitas, COUNT(*) AS insiden_ti FROM insiden_ti_siber GROUP BY id_entitas),
pg AS (SELECT id_entitas, COUNT(*) AS pengurus_aktif FROM pengurus_entitas WHERE status_jabatan='Aktif' GROUP BY id_entitas)
SELECT e.id_entitas, e.nama_entitas, j.prefix_entitas, s.kode_sektor, e.prinsip_operasi, e.status_entitas,
       pr.nama_lembaga_nyata, pr.kategori_kepemilikan, pr.kelompok_bank_kbmi, pr.status_perusahaan_terbuka,
       pr.id_konglomerasi, k.nama_konglomerasi, pr.peran_konglomerasi,
       lk.total_aset_rupiah, lk.ekuitas_rupiah, lk.laba_bersih_rupiah, tk.peringkat_komposit, tk.status_pengawasan,
       COALESCE(adu.jumlah_pengaduan,0) AS jumlah_pengaduan, COALESCE(adu.pengaduan_belum_selesai,0) AS pengaduan_belum_selesai,
       COALESCE(tm.temuan_terbuka,0) AS temuan_terbuka, COALESCE(sk.jumlah_sanksi,0) AS jumlah_sanksi,
       COALESCE(sk.sanksi_aktif,0) AS sanksi_aktif, COALESCE(sk.total_denda_rupiah,0) AS total_denda_rupiah,
       COALESCE(uk.kontrol_tidak_patuh,0) AS kontrol_tidak_patuh_tw_terakhir, COALESCE(it.insiden_ti,0) AS insiden_ti,
       COALESCE(pg.pengurus_aktif,0) AS pengurus_aktif
FROM master_entitas e
JOIN master_jenis_entitas j ON j.id_jenis_entitas = e.id_jenis_entitas
JOIN master_sektor s ON s.id_sektor = j.id_sektor
LEFT JOIN profil_entitas pr ON pr.id_entitas = e.id_entitas
LEFT JOIN master_konglomerasi_keuangan k ON k.id_konglomerasi = pr.id_konglomerasi
LEFT JOIN lk ON lk.id_entitas = e.id_entitas LEFT JOIN tk ON tk.id_entitas = e.id_entitas
LEFT JOIN adu ON adu.id_entitas = e.id_entitas LEFT JOIN tm ON tm.id_entitas = e.id_entitas
LEFT JOIN sk ON sk.id_entitas = e.id_entitas LEFT JOIN uk ON uk.id_entitas = e.id_entitas
LEFT JOIN it ON it.id_entitas = e.id_entitas LEFT JOIN pg ON pg.id_entitas = e.id_entitas;

CREATE VIEW v_eksposur_konglomerasi AS
SELECT k.id_konglomerasi, k.nama_konglomerasi, t.id_entitas, t.id_entitas_lawan,
       COUNT(*) AS jumlah_transaksi, SUM(t.nilai_rupiah) AS total_nilai_rupiah,
       SUM(t.disetujui_komisaris=0) AS tanpa_persetujuan, MAX(t.persen_dari_modal) AS persen_modal_tertinggi
FROM transaksi_pihak_terkait t JOIN master_konglomerasi_keuangan k ON k.id_konglomerasi = t.id_konglomerasi
WHERE t.hubungan = 'Sesama Anggota Konglomerasi'
GROUP BY k.id_konglomerasi, k.nama_konglomerasi, t.id_entitas, t.id_entitas_lawan;

CREATE VIEW v_kepatuhan_regulasi_entitas AS
SELECT h.id_triwulan, h.id_entitas, e.nama_entitas, r.id_regulasi, r.jenis_regulasi || ' ' || r.nomor || '/' || r.tahun AS regulasi,
       r.judul AS judul_regulasi, c.area_kontrol, c.nama_kontrol, h.nilai_aktual, c.operator, c.ambang_pengujian, h.hasil
FROM hasil_uji_kontrol h
JOIN kontrol_kepatuhan c ON c.id_kontrol = h.id_kontrol
JOIN master_regulasi r ON r.id_regulasi = c.id_regulasi
JOIN master_entitas e ON e.id_entitas = h.id_entitas;
"""


# ---------------------------------------------------------------- build
def main(src: str, dst: str) -> None:
    shutil.copyfile(src, dst)
    con = sqlite3.connect(dst)
    con.execute("PRAGMA foreign_keys=ON")
    cur = con.cursor()
    cur.executescript(DDL)

    ent = cur.execute("""SELECT e.id_entitas, j.prefix_entitas, e.prinsip_operasi, e.status_entitas,
                         e.id_satker_pengawas, j.id_jenis_entitas FROM master_entitas e
                         JOIN master_jenis_entitas j USING(id_jenis_entitas) ORDER BY e.id_entitas""").fetchall()
    E = {r[0]: dict(id=r[0], pfx=r[1], prinsip=r[2], status=r[3], satker=r[4], jenis=r[5]) for r in ent}
    SYN = [k for k in E if k not in REAL_BANKS]
    auditors = [r[0] for r in cur.execute("SELECT id_auditor FROM sdm_auditor WHERE status_aktif='Aktif'")]
    risk_lvl = {}
    for t in ("perbankan", "asuransi", "pasar_modal", "pvml", "dana_pensiun", "penjaminan", "iakd",
              "bursa_mineral", "derivatif_karbon"):
        for eid, lvl in cur.execute(f"SELECT id_entitas, tingkat_risiko FROM faktor_risiko_{t}"):
            risk_lvl[eid] = lvl
    riskw = {"Rendah": 0.6, "Sedang": 1.0, "Tinggi": 1.8}
    rf = {eid: riskw.get(risk_lvl.get(eid, "Sedang"), 1.0) for eid in E}
    for eid in E:  # variasi propensitas per entitas
        rf[eid] *= rng.uniform(0.8, 1.25)

    anomali = []
    anm = Seq("ANM", 3)

    def add_anom(kode, desk, tabel, eid=None, ref=None, cat=None):
        anomali.append((anm(), kode, desk, tabel, eid, ref, cat))

    # nonaktif dates (synthetic)
    nonaktif_date = {}
    for eid in SYN:
        if E[eid]["status"] == "Nonaktif":
            nonaktif_date[eid] = rand_date(d("2025-07-01"), d("2025-09-30"))

    # ---- periode triwulan
    tw_rows = []
    periods = {
        (year, kind, number): period_id
        for period_id, year, kind, number in cur.execute(
            "SELECT id_periode, tahun, jenis_periode, nomor_periode FROM periode_penilaian"
        )
    }
    for (y, q) in QUARTERS:
        parent = (y, "Tahunan", 1) if y == 2025 else (y, "Semesteran", (q + 1) // 2)
        per = periods.get(parent)
        tw_rows.append((f"TW-{y}-{q}", y, q, iso(q_start(y, q)), iso(q_end(y, q)), per))
    cur.executemany("INSERT INTO periode_triwulan VALUES (?,?,?,?,?,?)", tw_rows)
    TW = [r[0] for r in tw_rows]

    def active_in(eid, qend: date):
        nd = nonaktif_date.get(eid)
        return nd is None or qend <= nd

    # ---- regulasi
    reg_rows = []
    for (rid, jenis, nomor, tahun, judul, cak, status, pengubah, url) in REGULASI:
        penerbit = "DPR RI dan Presiden" if jenis == "UU" else "Otoritas Jasa Keuangan"
        catatan = ("Nomor dan judul diverifikasi dari url_sumber pada 2026-11-05." if url else
                   "Undang-undang yang dikenal luas; url_sumber belum dilampirkan, verifikasi di JDIH sebelum dirujuk.")
        reg_rows.append((rid, jenis, nomor, tahun, judul, cak, penerbit, status, None, url, catatan))
    cur.executemany("INSERT INTO master_regulasi VALUES (?,?,?,?,?,?,?,?,?,?,?)", reg_rows)
    cur.executemany("UPDATE master_regulasi SET id_regulasi_pengubah=? WHERE id_regulasi=?",
                    [(r[7], r[0]) for r in REGULASI if r[7]])
    jenis_by_pfx = {r[1]: r[0] for r in cur.execute("SELECT id_jenis_entitas, prefix_entitas FROM master_jenis_entitas")}
    rje = []
    for r in REGULASI:
        rid, cak = r[0], r[5]
        pfxs = REG_PREFIX_OVERRIDE.get(rid) or (ALL_PREFIX if cak == "LINTAS" else SEKTOR_PREFIX[cak])
        rje += [(rid, jenis_by_pfx[p]) for p in pfxs]
    cur.executemany("INSERT INTO regulasi_jenis_entitas VALUES (?,?)", rje)

    kseq = Seq("KTR", 3)
    kontrol = []
    for (rid, area, nama, metrik, op, amb, pfxs, tabel) in KONTROL:
        kid = kseq()
        freq = "Bulanan dirangkum triwulanan" if tabel == "pelaporan_apu_ppt" else "Triwulanan"
        berlaku = "SEMUA" if pfxs == ALL_PREFIX else ",".join(pfxs)
        kontrol.append(dict(id=kid, rid=rid, metrik=metrik, op=op, amb=amb, pfxs=pfxs, tabel=tabel))
        cur.execute("INSERT INTO kontrol_kepatuhan (id_kontrol,id_regulasi,area_kontrol,nama_kontrol,metrik,operator,"
                    "ambang_pengujian,frekuensi,berlaku_untuk,tabel_sumber) VALUES (?,?,?,?,?,?,?,?,?,?)",
                    (kid, rid, area, nama, metrik, op, amb, freq, berlaku, tabel))

    # ---- pihak terkait (non-LJK)
    pseq = Seq("PHK", 3)
    pihak = []

    def new_pihak(nama, jenis, negara="Indonesia", sektor=None, ket=None):
        pid = pseq()
        npwp = "99" + "".join(str(rng.randint(0, 9)) for _ in range(14)) if jenis not in (
            "Masyarakat (Publik)",) else None
        pihak.append((pid, nama, jenis, negara, sektor, npwp, iso(rand_date(d("1975-01-01"), d("2015-12-31"))), ket))
        return pid

    pid_pusat = new_pihak("Pemerintah Pusat (Sintetis)", "Pemerintah Pusat", sektor="Pemerintahan",
                          ket="Representasi sintetis kepemilikan negara.")
    pid_publik = new_pihak("Masyarakat (Publik)", "Masyarakat (Publik)", sektor=None,
                           ket="Agregat kepemilikan publik di bawah 5 persen.")
    pemda = [new_pihak(f"Pemerintah Daerah Sintetis {i:02d}", "Pemerintah Daerah", sektor="Pemerintahan")
             for i in range(1, 9)]
    asing = [new_pihak(f"Foreign Financial Holding Sintetis {c}", "Investor Institusi Asing", negara=n,
                       sektor="Jasa Keuangan") for c, n in
             [("A", "Singapura"), ("B", "Jepang"), ("C", "Korea Selatan"), ("D", "Malaysia"), ("E", "Belanda"),
              ("F", "Amerika Serikat")]]
    korporasi = [new_pihak(f"PT Korporasi Non-Keuangan Sintetis {i:02d}", "Korporasi Non-Keuangan",
                           sektor=pick(["Properti", "Pertambangan", "Perkebunan", "Ritel", "Telekomunikasi",
                                        "Manufaktur", "Logistik"])) for i in range(1, 31)]
    koperasi = [new_pihak(f"Koperasi Sintetis {i:02d}", "Koperasi", sektor="Simpan Pinjam") for i in range(1, 5)]

    # ---- orang
    oseq = Seq("ORG", 5)
    orang = {}
    used_nik = set()

    def new_orang(min_age=35, max_age=68, wna=False):
        oid = oseq()
        jk = pick(["L", "P"], [0.68, 0.32])
        fn = pick(FIRST_M if jk == "L" else FIRST_F)
        nama = f"{fn} {pick(LAST)}" if rng.random() < 0.85 else f"{fn} {pick(FIRST_M)} {pick(LAST)}"
        lahir = rand_date(date(2026 - max_age, 1, 1), date(2026 - min_age, 12, 31))
        kode, kota = pick(KOTA)
        while True:
            dd = lahir.day + (40 if jk == "P" else 0)
            nik = f"99{kode}{rng.randint(1, 99):02d}{dd:02d}{lahir.month:02d}{lahir.year % 100:02d}{rng.randint(1, 9999):04d}"
            if nik not in used_nik:
                used_nik.add(nik)
                break
        orang[oid] = dict(id=oid, nik=nik, nama=nama, jk=jk, lahir=iso(lahir),
                          wn="Asing" if wna else "Indonesia", kota=kota,
                          pend=pick(["S1", "S2", "S3"], [0.35, 0.55, 0.10]), blacklist=0)
        return oid

    # ---- konglomerasi
    by_pfx = {}
    for eid in SYN:
        by_pfx.setdefault(E[eid]["pfx"], []).append(eid)
    for v in by_pfx.values():
        rng.shuffle(v)
    pool = {k: [x for x in v if E[x]["status"] == "Aktif"] for k, v in by_pfx.items()}

    def take(pfx, prinsip=None):
        lst = pool.get(pfx, [])
        for i, x in enumerate(lst):
            if prinsip is None or E[x]["prinsip"] == prinsip:
                return lst.pop(i)
        return None

    kgl_seq, akg_seq = Seq("KGL", 3), Seq("AKG", 4)
    konglo = []
    profil_kgl = {}
    pengendali_kgl = {}
    kgl_specs = [
        ("Pemerintah", 4), ("Swasta Nasional", 8), ("Asing", 3), ("Campuran", 3),
    ]
    huruf = iter("ABCDEFGHIJKLMNOPQRSTUVWXYZ")
    for kategori, n in kgl_specs:
        for _ in range(n):
            kid = kgl_seq()
            name = f"Konglomerasi Keuangan Sintetis {next(huruf)}"
            if kategori == "Pemerintah":
                pengendali = new_pihak(f"PT Holding Keuangan Negara Sintetis {kid[-2:]}", "Perusahaan Induk Non-LJK",
                                       sektor="Perusahaan Induk", ket="Dimiliki Pemerintah Pusat (sintetis).")
            elif kategori == "Asing":
                pengendali = pick(asing)
            else:
                pengendali = new_pihak(f"PT Grup Investama Sintetis {kid[-2:]}", "Perusahaan Induk Non-LJK",
                                       sektor="Perusahaan Induk")
            members = []
            utama = take("BANK", "Konvensional") or take("INS")
            members.append(utama)
            if rng.random() < 0.7:
                m = take("BANK", "Syariah")
                if m: members.append(m)
            for pfx, p in (("INS", 0.95), ("INS", 0.5), ("PM", 0.85), ("FIN", 0.7), ("VC", 0.35), ("PEN", 0.35),
                           ("GUA", 0.25), ("LPB", 0.25), ("PAWN", 0.15), ("MFI", 0.1), ("ITSK", 0.2), ("CRY", 0.1)):
                if rng.random() < p:
                    m = take(pfx)
                    if m: members.append(m)
            struktur = pick(["Vertikal", "Horizontal", "Campuran"], [0.45, 0.3, 0.25])
            sectors = {E[m]["pfx"] for m in members}
            status_pikk = ("PIKK Ditetapkan" if len(members) >= 5 and rng.random() < 0.6 else
                           "Dalam Proses Pembentukan PIKK" if len(members) >= 4 else "Belum Diwajibkan")
            konglo.append((kid, name, utama, pengendali, kategori, struktur, status_pikk,
                           iso(rand_date(d("2021-01-01"), d("2025-06-30"))), E[utama]["satker"],
                           f"Mencakup {len(members)} LJK lintas {len(sectors)} jenis usaha."))
            pengendali_kgl[kid] = (pengendali, kategori, struktur, utama)
            for m in members:
                peran = "Entitas Utama" if m == utama else "Anggota"
                pct = 100.0 if m == utama and struktur != "Vertikal" else round(rng.uniform(51, 99.9), 2)
                profil_kgl[m] = (kid, peran, pct)
    cur.executemany("INSERT INTO master_pihak_terkait VALUES (?,?,?,?,?,?,?,?)", pihak)
    cur.executemany("INSERT INTO master_konglomerasi_keuangan VALUES (?,?,?,?,?,?,?,?,?,?)", konglo)
    akg_rows = []
    for m, (kid, peran, pct) in sorted(profil_kgl.items(), key=lambda x: (x[1][0], x[0])):
        kd = next(k for k in konglo if k[0] == kid)
        akg_rows.append((akg_seq(), kid, m, peran, pct, kd[7], None))
    cur.executemany("INSERT INTO anggota_konglomerasi VALUES (?,?,?,?,?,?,?)", akg_rows)

    # ---- profil entitas
    prov = ["DKI Jakarta", "Jawa Barat", "Jawa Timur", "Jawa Tengah", "Banten", "Sumatera Utara", "Bali",
            "Sulawesi Selatan", "Kalimantan Timur", "DI Yogyakarta"]
    profil = {}
    tbk_code = set()
    for eid, e in E.items():
        if eid in REAL_BANKS:
            profil[eid] = (eid, 1, None, None, None, None, None, None, None, None, None, None, None, None,
                           None, None, "Nama lembaga nyata: data sintetis v3.0 sengaja tidak diisi.")
            continue
        pfx = e["pfx"]
        kid, peran, _ = profil_kgl.get(eid, (None, None, None))
        if kid:
            kat = {"Pemerintah": "BUMN", "Swasta Nasional": "Swasta Nasional", "Asing": "Asing",
                   "Campuran": "Campuran"}[pengendali_kgl[kid][1]]
        else:
            kat = pick(["BUMD/BPD", "Swasta Nasional", "Asing", "Campuran"], [0.25, 0.55, 0.1, 0.1]) if pfx == "BANK" \
                else ("Koperasi" if pfx == "MFI" and rng.random() < 0.4 else
                      pick(["BUMN", "Swasta Nasional", "Asing", "Campuran"], [0.07, 0.75, 0.1, 0.08]))
        kbmi = pick(["KBMI 1", "KBMI 2", "KBMI 3", "KBMI 4"], [0.45, 0.3, 0.15, 0.1]) if pfx == "BANK" else None
        if pfx == "BANK" and kid and peran == "Entitas Utama":
            kbmi = pick(["KBMI 3", "KBMI 4"])
        model = {"BANK": pick(["Bank Umum Konvensional", "Bank Digital", "Bank Umum"]) if e["prinsip"] == "Konvensional"
                 else "Bank Umum Syariah", "INS": pick(["Asuransi Jiwa", "Asuransi Umum", "Reasuransi"]),
                 "PM": pick(["Perusahaan Efek", "Manajer Investasi", "Perusahaan Efek dan Manajer Investasi"]),
                 "PEN": pick(["DPPK", "DPLK"]), "GUA": "Penjaminan Kredit", "FIN": pick(["Multiguna", "Investasi",
                 "Modal Kerja"]), "VC": "Modal Ventura", "MFI": "LKM", "PAWN": "Pergadaian", "LPB": "LPBBTI",
                 "ITSK": pick(["Agregasi Jasa Keuangan", "Penilaian Kredit Alternatif", "Regtech"]),
                 "CRY": "Pedagang Aset Keuangan Digital", "DER": "Pialang Berjangka", "CARB": "Pengguna Jasa Bursa Karbon",
                 "BMKS": "Anggota Bursa Komoditas"}.get(pfx)
        uus = (1 if rng.random() < 0.3 else 0) if pfx in ("BANK", "INS") and e["prinsip"] == "Konvensional" else (
            0 if pfx in ("BANK", "INS") else None)
        tbk = 1 if (pfx in ("BANK", "INS", "FIN", "PM") and rng.random() < 0.35) else 0
        code = None
        if tbk:
            while True:
                code = "Z" + "".join(rng.choice("ABCDEFGHJKLMNPQRSTUVWXY") for _ in range(3))
                if code not in tbk_code:
                    tbk_code.add(code)
                    break
        modal = int(rng.uniform(0.5, 3) * {"BANK": 3e12, "INS": 1e12, "PM": 5e10, "FIN": 1e11}.get(pfx, 2.5e10))
        kantor = {"BANK": rng.randint(20, 900), "INS": rng.randint(5, 120), "PAWN": rng.randint(10, 400),
                  "MFI": rng.randint(1, 30), "FIN": rng.randint(10, 250)}.get(pfx, rng.randint(1, 15))
        pegawai = kantor * rng.randint(8, 40)
        nd = nonaktif_date.get(eid)
        profil[eid] = (eid, 0, kat, kbmi, model, uus, tbk, code, kid, peran, modal, pick(prov), kantor, pegawai,
                       iso(nd), "Pencabutan izin usaha (sintetis)" if nd else None, None)
    cur.executemany("INSERT INTO profil_entitas VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)", list(profil.values()))

    # ---- pengurus
    gseq, fseq = Seq("PGR", 5), Seq("FPT", 5)
    pengurus, fpt = [], []
    active_dirs = {}  # eid -> list of (oid, jabatan, organ)

    def add_pengurus(eid, oid, organ, jab, indep, mulai, akhir, status):
        gid = gseq()
        pengurus.append((gid, eid, oid, organ, jab, indep, iso(mulai), iso(akhir), status))
        return gid

    def add_fpt(oid, eid, jab, aju, hasil="Disetujui", jenis="Penilaian Kemampuan dan Kepatutan", reg=None):
        fid = fseq()
        keputusan = None if hasil == "Dalam Proses" else aju + timedelta(days=rng.randint(14, 75))
        pred = {"Disetujui": "Lulus", "Tidak Disetujui": "Tidak Lulus"}.get(hasil)
        if reg is None:
            reg = "REG-016" if E[eid]["pfx"] in ("ITSK", "CRY") and aju >= d("2025-10-01") else None
            if jenis == "Penilaian Kembali":
                reg = "REG-015"
        fpt.append((fid, oid, eid, jenis, jab, iso(aju), iso(keputusan), hasil, pred, reg, pick(auditors)))
        return fid

    size = {"BANK": (5, 9, 4, 7), "INS": (4, 6, 3, 5), "PM": (3, 5, 2, 4), "FIN": (3, 5, 2, 4)}
    for eid in SYN:
        pfx = E[eid]["pfx"]
        nd_min, nd_max, nk_min, nk_max = size.get(pfx, (2, 3, 2, 3))
        nd_ = rng.randint(nd_min, nd_max)
        nk = rng.randint(nk_min, nk_max)
        end_cap = nonaktif_date.get(eid)
        jab_dir = ["Direktur Utama", "Direktur Kepatuhan", "Direktur Manajemen Risiko", "Direktur Keuangan",
                   "Direktur Operasional", "Direktur Bisnis", "Direktur Teknologi Informasi", "Direktur", "Direktur"][:nd_]
        jab_kom = ["Komisaris Utama"] + ["Komisaris Independen"] * max(1, (nk + 1) // 2) + ["Komisaris"] * nk
        jab_kom = jab_kom[:nk]
        roles = [("Direksi", j, 0) for j in jab_dir] + [("Dewan Komisaris", j, int("Independen" in j)) for j in jab_kom]
        if E[eid]["prinsip"] == "Syariah" or profil[eid][5] == 1:
            roles += [("Dewan Pengawas Syariah", "Ketua DPS", 0), ("Dewan Pengawas Syariah", "Anggota DPS", 0)]
        active_dirs[eid] = []
        for organ, jab, indep in roles:
            # riwayat: pejabat sebelumnya (berakhir)
            if rng.random() < 0.35:
                old = new_orang()
                m0 = rand_date(d("2018-01-01"), d("2021-12-31"))
                a0 = rand_date(d("2022-01-01"), d("2024-06-30"))
                add_fpt(old, eid, jab, m0 - timedelta(days=rng.randint(30, 90)))
                add_pengurus(eid, old, organ, jab, indep, m0, a0, pick(["Berakhir", "Mengundurkan Diri", "Diberhentikan"],
                                                                        [0.7, 0.2, 0.1]))
                mulai = a0 + timedelta(days=rng.randint(1, 60))
            else:
                mulai = rand_date(d("2020-03-01"), d("2026-06-30"))
            oid = new_orang(wna=(profil[eid][2] == "Asing" and rng.random() < 0.3))
            add_fpt(oid, eid, jab, mulai - timedelta(days=rng.randint(30, 100)))
            if rng.random() < 0.08 and mulai + timedelta(days=200) < d("2026-09-30"):
                add_fpt(oid, eid, jab, rand_date(mulai + timedelta(days=200), d("2026-09-30")),
                        hasil=pick(["Disetujui", "Dalam Proses"], [0.8, 0.2]), jenis="Penilaian Kembali")
            if end_cap:
                add_pengurus(eid, oid, organ, jab, indep, mulai, end_cap, "Berakhir")
            else:
                add_pengurus(eid, oid, organ, jab, indep, mulai, None, "Aktif")
                active_dirs[eid].append((oid, jab, organ))

    # Anomali A1: rangkap jabatan direksi pada 2 LJK (8 kasus)
    active_syn = [e for e in SYN if E[e]["status"] == "Aktif"]
    for _ in range(8):
        a, b = rng.sample(active_syn, 2)
        oid, jab, organ = next((x for x in active_dirs[a] if x[2] == "Direksi" and x[1] != "Direktur Utama"),
                               active_dirs[a][0])
        mulai = rand_date(d("2025-01-01"), d("2026-08-31"))
        gid = add_pengurus(b, oid, "Direksi", "Direktur", 0, mulai, None, "Aktif")
        add_anom("A1_RANGKAP_DIREKSI", "Orang yang sama menjabat direksi aktif di dua LJK berbeda.",
                 "pengurus_entitas", b, gid, f"id_orang {oid} juga direksi di {a}")
    # Anomali A2: pengurus aktif tanpa kelulusan fit & proper (6 kasus)
    for _ in range(6):
        eid = rng.choice(active_syn)
        oid = new_orang()
        mulai = rand_date(d("2025-06-01"), d("2026-08-31"))
        hasil = pick(["Tidak Disetujui", "Dalam Proses"])
        fid = add_fpt(oid, eid, "Direktur", mulai - timedelta(days=40), hasil=hasil)
        gid = add_pengurus(eid, oid, "Direksi", "Direktur", 0, mulai, None, "Aktif")
        add_anom("A2_PENGURUS_TANPA_FPT_LULUS", "Pengurus aktif padahal penilaian kemampuan dan kepatutan "
                 f"berstatus '{hasil}'.", "pengurus_entitas, penilaian_kemampuan_kepatutan", eid, gid, fid)
    # Anomali A10: orang dalam daftar hitam menjadi komisaris
    for _ in range(3):
        eid = rng.choice(active_syn)
        oid = new_orang()
        orang[oid]["blacklist"] = 1
        mulai = rand_date(d("2025-03-01"), d("2026-07-31"))
        add_fpt(oid, eid, "Komisaris", mulai - timedelta(days=45))
        gid = add_pengurus(eid, oid, "Dewan Komisaris", "Komisaris", 0, mulai, None, "Aktif")
        add_anom("A10_PENGURUS_DAFTAR_HITAM", "Pengurus aktif tercatat dalam daftar hitam (status_daftar_hitam=1).",
                 "master_orang, pengurus_entitas", eid, gid, oid)

    # ---- kepemilikan saham
    kseq2 = Seq("KPS", 5)
    kps = []

    def add_kps(dimiliki_e=None, dimiliki_p=None, jenis="Pihak", o=None, p=None, e_=None, pct=0.0, psp="Non-PSP",
                mulai=None, akhir=None):
        kps.append((kseq2(), dimiliki_e, dimiliki_p, jenis, o, p, e_, round(pct, 2), psp,
                    iso(mulai or rand_date(d("2019-01-01"), d("2024-12-31"))), iso(akhir)))
        return kps[-1][0]

    psp_people = []
    for kid, (pengendali, kategori, struktur, utama) in pengendali_kgl.items():
        if kategori == "Pemerintah":
            add_kps(dimiliki_p=pengendali, jenis="Pihak", p=pid_pusat, pct=100, psp="PSP")
        elif kategori in ("Swasta Nasional", "Campuran"):
            # UBO: individu pendiri memiliki holding
            ubo = new_orang(50, 75)
            psp_people.append(ubo)
            add_kps(dimiliki_p=pengendali, jenis="Orang", o=ubo, pct=rng.uniform(55, 80), psp="PSP")
            add_kps(dimiliki_p=pengendali, jenis="Orang", o=new_orang(30, 60), pct=rng.uniform(5, 20))
            if kategori == "Campuran":
                add_kps(dimiliki_p=pengendali, jenis="Pihak", p=rng.choice(asing), pct=rng.uniform(10, 25))
        members = [m for m, v in profil_kgl.items() if v[0] == kid]
        for m in members:
            tbk = profil[m][6] == 1
            pub = rng.uniform(10, 40) if tbk else 0.0
            if struktur == "Vertikal" and m != utama:
                add_kps(dimiliki_e=m, jenis="Entitas LJK", e_=utama, pct=profil_kgl[m][2] - pub if
                        profil_kgl[m][2] - pub > 50 else 51.0, psp="PSP")
                main_pct = profil_kgl[m][2] - pub if profil_kgl[m][2] - pub > 50 else 51.0
            else:
                main_pct = max(51.0, 100 - pub - rng.uniform(0, 15))
                add_kps(dimiliki_e=m, jenis="Pihak", p=pengendali, pct=main_pct, psp="PSP")
            rest = 100 - main_pct - pub
            if pub:
                add_kps(dimiliki_e=m, jenis="Pihak", p=pid_publik, pct=pub, psp="Publik")
            if rest > 0.01:
                add_kps(dimiliki_e=m, jenis="Pihak", p=rng.choice(korporasi), pct=rest)
    for eid in SYN:
        if eid in profil_kgl:
            continue
        kat, tbk = profil[eid][2], profil[eid][6] == 1
        pub = rng.uniform(10, 45) if tbk else 0.0
        if kat == "BUMN":
            ctrl = ("Pihak", None, pid_pusat)
        elif kat == "BUMD/BPD":
            ctrl = ("Pihak", None, rng.choice(pemda))
        elif kat == "Asing":
            ctrl = ("Pihak", None, rng.choice(asing))
        elif kat == "Koperasi":
            ctrl = ("Pihak", None, rng.choice(koperasi))
        elif rng.random() < 0.55:
            o = new_orang(45, 75)
            psp_people.append(o)
            ctrl = ("Orang", o, None)
        else:
            ctrl = ("Pihak", None, rng.choice(korporasi))
        main_pct = max(25.0, (100 - pub) * rng.uniform(0.55, 0.95))
        add_kps(dimiliki_e=eid, jenis=ctrl[0], o=ctrl[1], p=ctrl[2], pct=main_pct, psp="PSP")
        rest = 100 - main_pct - pub
        if pub:
            add_kps(dimiliki_e=eid, jenis="Pihak", p=pid_publik, pct=pub, psp="Publik")
        while rest > 0.01:
            part = rest if rest < 8 else rng.uniform(3, rest)
            if rng.random() < 0.5:
                add_kps(dimiliki_e=eid, jenis="Orang", o=new_orang(35, 70), pct=part)
            else:
                add_kps(dimiliki_e=eid, jenis="Pihak", p=rng.choice(korporasi), pct=part)
            rest -= part
    # FPT untuk PSP perorangan
    for o in psp_people:
        owned = [k for k in kps if k[4] == o and k[8] == "PSP"]
        tgt = owned[0][1] if owned and owned[0][1] else rng.choice(SYN)
        add_fpt(o, tgt, "Pemegang Saham Pengendali", rand_date(d("2019-01-01"), d("2023-12-31")))
    # Anomali A9: kepemilikan silang melingkar antar dua korporasi
    for _ in range(2):
        a, b = rng.sample(korporasi, 2)
        k1 = add_kps(dimiliki_p=a, jenis="Pihak", p=b, pct=rng.uniform(20, 40))
        k2 = add_kps(dimiliki_p=b, jenis="Pihak", p=a, pct=rng.uniform(20, 40))
        add_anom("A9_KEPEMILIKAN_MELINGKAR", "Dua korporasi saling memiliki saham (cross-holding melingkar).",
                 "kepemilikan_saham", None, k1, k2)
    # Anomali A12: total kepemilikan entitas tidak 100 persen (data quality)
    for _ in range(4):
        eid = rng.choice([e for e in SYN if e not in profil_kgl])
        k = add_kps(dimiliki_e=eid, jenis="Orang", o=new_orang(), pct=rng.uniform(3, 9))
        add_anom("A12_TOTAL_SAHAM_TIDAK_100", "Total kepemilikan aktif entitas melebihi 100 persen.",
                 "kepemilikan_saham", eid, k)
    # Anomali A11b: pengurus aktif juga PSP perorangan di LJK lain
    for o in rng.sample(psp_people, min(4, len(psp_people))):
        eid = rng.choice(active_syn)
        mulai = rand_date(d("2024-06-01"), d("2026-06-30"))
        add_fpt(o, eid, "Komisaris Utama", mulai - timedelta(days=50))
        gid = add_pengurus(eid, o, "Dewan Komisaris", "Komisaris", 0, mulai, None, "Aktif")
        add_anom("A13_PSP_MERANGKAP_PENGURUS", "PSP perorangan suatu LJK/holding juga menjadi komisaris di LJK lain.",
                 "kepemilikan_saham, pengurus_entitas", eid, gid, o)

    # ---- hubungan keluarga (termasuk anomali A3 di entitas yang sama)
    hseq = Seq("HKL", 4)
    hk = []
    all_people = list(orang)
    for _ in range(140):
        a, b = rng.sample(all_people, 2)
        hk.append((hseq(), a, b, pick(["Suami/Istri", "Orang Tua-Anak", "Saudara Kandung", "Mertua-Menantu", "Ipar"]),
                   0))
    for _ in range(7):
        eid = rng.choice(active_syn)
        dirs = [x for x in active_dirs[eid] if x[2] == "Direksi"]
        koms = [x for x in active_dirs[eid] if x[2] == "Dewan Komisaris"]
        if dirs and koms:
            a, b = rng.choice(dirs)[0], rng.choice(koms)[0]
            hid = hseq()
            hk.append((hid, a, b, pick(["Suami/Istri", "Saudara Kandung", "Orang Tua-Anak"]), 0))
            add_anom("A3_KELUARGA_DIREKSI_KOMISARIS", "Anggota direksi dan dewan komisaris pada LJK yang sama "
                     "memiliki hubungan keluarga.", "hubungan_keluarga, pengurus_entitas", eid, hid)
    hk = [(h[0], h[1], h[2], h[3], 1 if h[3] in ("Suami/Istri", "Orang Tua-Anak") else 2) for h in hk]

    cur.executemany("INSERT INTO master_orang VALUES (?,?,?,?,?,?,?,?,?)",
                    [(o["id"], o["nik"], o["nama"], o["jk"], o["lahir"], o["wn"], o["kota"], o["pend"], o["blacklist"])
                     for o in orang.values()])
    cur.executemany("INSERT INTO hubungan_keluarga VALUES (?,?,?,?,?)", hk)
    cur.executemany("INSERT INTO pengurus_entitas VALUES (?,?,?,?,?,?,?,?,?)", pengurus)
    cur.executemany("INSERT INTO penilaian_kemampuan_kepatutan VALUES (?,?,?,?,?,?,?,?,?,?,?)", fpt)
    cur.executemany("INSERT INTO kepemilikan_saham VALUES (?,?,?,?,?,?,?,?,?,?,?)", kps)

    # ---- laporan keuangan dan rasio triwulanan
    fr_bank = {r[0]: r[1:] for r in cur.execute(
        "SELECT id_entitas, rasio_npl_persen, rasio_car_persen, total_aset_rupiah FROM faktor_risiko_perbankan")}
    fr_ins = {r[0]: r[1:] for r in cur.execute(
        "SELECT id_entitas, rasio_rbc_persen, rasio_klaim_persen, cadangan_teknis_rupiah FROM faktor_risiko_asuransi")}
    fr_pvml = {r[0]: r[1] for r in cur.execute(
        "SELECT id_entitas, rasio_pembiayaan_bermasalah_persen FROM faktor_risiko_pvml")}
    fr_pen = {r[0]: r[1] for r in cur.execute("SELECT id_entitas, rasio_pendanaan_persen FROM faktor_risiko_dana_pensiun")}
    fr_gua = {r[0]: r[1] for r in cur.execute("SELECT id_entitas, rasio_klaim_persen FROM faktor_risiko_penjaminan")}
    fr_pm = {r[0]: r[1] for r in cur.execute("SELECT id_entitas, kapitalisasi_pasar_rupiah FROM faktor_risiko_pasar_modal")}

    lseq, bseq, aseq, nseq, iseq, tseq = (Seq("LKE", 5), Seq("RBK", 5), Seq("RAS", 5), Seq("RNB", 5), Seq("IPI", 5),
                                          Seq("TKS", 4))
    lk_rows, rb_rows, ra_rows, rn_rows, ip_rows, tk_rows = [], [], [], [], [], []
    metric = {}  # (eid, tw) -> dict metrik
    deteriorate = sorted(rng.sample([e for e in SYN if E[e]["pfx"] in ("BANK", "INS", "FIN")], 8))
    for eid in deteriorate:
        add_anom("A8_MEMBURUK_TAPI_SEHAT", "Rasio utama memburuk tiga triwulan berturut-turut (2026), "
                 "tetapi peringkat komposit tetap 1-2.", "rasio_*_triwulanan, tingkat_kesehatan_entitas", eid)

    def walk(target, n, vol, lo, hi, worsen=0.0):
        # nilai pada indeks Q2-2026 (idx 9) = target; mundur/maju dengan random walk
        vals = [None] * n
        vals[9] = target
        for i in range(8, -1, -1):
            vals[i] = clamp(vals[i + 1] * (1 + rng.uniform(-vol, vol)), lo, hi)
        vals[10] = clamp(vals[9] * (1 + rng.uniform(-vol, vol)) + worsen, lo, hi)
        return vals

    n = len(TW)
    for eid in SYN:
        pfx = E[eid]["pfx"]
        w = rf[eid]
        bad = eid in deteriorate
        base_aset = {"BANK": fr_bank.get(eid, (0, 0, 6e10))[2], "INS": rng.uniform(8e9, 3e10),
                     "PM": rng.uniform(2e9, 2e10), "PEN": rng.uniform(5e9, 2e10)}.get(pfx, rng.uniform(5e8, 8e9))
        aset = walk(base_aset, n, 0.04, base_aset * 0.5, base_aset * 1.6)
        for i, tw in enumerate(TW):
            y, q = QUARTERS[i]
            if not active_in(eid, q_end(y, q)):
                continue
            ta = int(aset[i])
            lev = {"BANK": 0.88, "INS": 0.75, "FIN": 0.8, "LPB": 0.5}.get(pfx, 0.45)
            liab = int(ta * clamp(lev + rng.uniform(-0.04, 0.04) + (0.03 if bad and i >= 8 else 0), 0.1, 0.97))
            eq = ta - liab
            pend = int(ta * rng.uniform(0.015, 0.03))
            margin = rng.uniform(-0.05, 0.25) / w - (0.15 if bad and i >= 8 else 0)
            laba = int(pend * margin)
            sub = q_end(y, q) + timedelta(days=rng.randint(20, 40) + (int(15 * w) if rng.random() < 0.1 * w else 0))
            lk_rows.append((lseq(), eid, tw, ta, liab, eq, pend, pend - laba, laba, int(ta * rng.uniform(0.03, 0.12)),
                            iso(sub), "Audited" if q == 4 else "Unaudited"))
            metric[(eid, tw)] = {"ekuitas_rupiah": eq}
        idxs = [i for i, (y, q) in enumerate(QUARTERS) if active_in(eid, q_end(y, q))]
        if pfx == "BANK":
            npl0, car0, _ = fr_bank[eid]
            npl = walk(npl0, n, 0.12, 0.2, 15, worsen=0.8 if bad else 0)
            car = walk(car0, n, 0.05, 8, 35, worsen=-1.5 if bad else 0)
            if bad:
                npl[8], npl[9], npl[10] = npl[9] * 0.85, npl[9], npl[9] * 1.25
            for i in idxs:
                tw = TW[i]
                dpk = int(aset[i] * rng.uniform(0.65, 0.8))
                kredit = int(dpk * rng.uniform(0.75, 1.0))
                m = dict(rasio_kpmm_persen=round(car[i], 2), npl_gross_persen=round(npl[i], 2),
                         npl_net_persen=round(npl[i] * rng.uniform(0.35, 0.6), 2),
                         ldr_fdr_persen=round(kredit / dpk * 100, 2), roa_persen=round(rng.uniform(-0.5, 3.0) / w, 2),
                         roe_persen=round(rng.uniform(-3, 20) / w, 2), nim_nom_persen=round(rng.uniform(2.5, 6.5), 2),
                         bopo_persen=round(clamp(rng.uniform(65, 92) * (w ** 0.25) + (6 if bad and i >= 9 else 0), 50, 130), 2),
                         lcr_persen=round(rng.uniform(85, 260) / (w ** 0.3), 2),
                         nsfr_persen=round(rng.uniform(92, 160) / (w ** 0.15), 2), casa_persen=round(rng.uniform(35, 80), 2))
                rb_rows.append((bseq(), eid, tw, *m.values(), dpk, kredit, int(kredit * npl[i] / 100 * rng.uniform(0.8, 1.4))))
                metric[(eid, tw)].update(m)
        elif pfx == "INS":
            rbc0, klm0, cad0 = fr_ins[eid]
            rbc = walk(rbc0, n, 0.08, 60, 450, worsen=-25 if bad else 0)
            klm = walk(klm0, n, 0.08, 20, 140)
            lini = profil[eid][4]
            for i in idxs:
                tw = TW[i]
                prem = int(aset[i] * rng.uniform(0.04, 0.09))
                m = dict(rasio_rbc_persen=round(rbc[i], 2), rasio_likuiditas_persen=round(rng.uniform(80, 220) / (w ** 0.3), 2),
                         rasio_klaim_persen=round(klm[i], 2))
                ra_rows.append((aseq(), eid, tw, lini, *m.values(), prem, int(prem * klm[i] / 100),
                                int(cad0 * rng.uniform(0.85, 1.15)), int(aset[i] * rng.uniform(0.5, 0.8))))
                metric[(eid, tw)].update(m)
        elif pfx in ("FIN", "VC", "MFI", "PAWN", "LPB", "GUA", "PEN"):
            npf0 = fr_pvml.get(eid, rng.uniform(1, 6))
            npf = walk(npf0, n, 0.12, 0.2, 20, worsen=0.9 if bad else 0)
            gear = walk(rng.uniform(2, 8) * (w ** 0.5) if pfx != "GUA" else rng.uniform(5, 18), n, 0.08, 0.5, 30)
            pen0 = fr_pen.get(eid, None)
            pend_ = walk(pen0, n, 0.04, 60, 160) if pen0 else None
            gua0 = fr_gua.get(eid, None)
            for i in idxs:
                tw = TW[i]
                m = {}
                if pfx in ("FIN", "VC", "MFI", "PAWN"):
                    m["npf_persen"] = round(npf[i], 2)
                if pfx in ("FIN", "VC", "GUA"):
                    m["gearing_ratio_kali"] = round(gear[i], 2)
                if pfx == "LPB":
                    m["twp90_persen"] = round(npf[i], 2)
                if pfx == "PEN":
                    m["rasio_pendanaan_persen"] = round(pend_[i], 2) if pend_ else None
                rn_rows.append((nseq(), eid, tw, m.get("npf_persen"), m.get("gearing_ratio_kali"), m.get("twp90_persen"),
                                round(100 - m["twp90_persen"], 2) if "twp90_persen" in m else None,
                                m.get("rasio_pendanaan_persen"),
                                round(gua0 * rng.uniform(0.85, 1.15), 2) if gua0 else None,
                                int(aset[i] * rng.uniform(0.5, 0.85)) if pfx != "PEN" else None,
                                rng.randint(500, 400_000)))
                metric[(eid, tw)].update(m)
        elif pfx in ("PM", "ITSK", "CRY", "DER", "CARB", "BMKS"):
            for i in idxs:
                tw = TW[i]
                m = {}
                row = dict(mkbd_rupiah=None, nilai_transaksi_rupiah=int(aset[i] * rng.uniform(2, 15)),
                           jumlah_nasabah_pengguna=rng.randint(1_000, 2_000_000), porsi_aset_di_kustodian_persen=None,
                           volume_unit_karbon_ton=None, jumlah_double_counting=None, kapitalisasi_pasar_rupiah=None)
                if pfx == "PM":
                    row["mkbd_rupiah"] = int(rng.uniform(1.5e10, 2e11) / (w ** 0.5))
                    if profil[eid][6] == 1 and eid in fr_pm:
                        row["kapitalisasi_pasar_rupiah"] = int(fr_pm[eid] * rng.uniform(0.85, 1.15))
                    m["mkbd_rupiah"] = row["mkbd_rupiah"]
                if pfx == "CRY":
                    row["porsi_aset_di_kustodian_persen"] = round(clamp(rng.uniform(60, 99) / (w ** 0.2), 30, 100), 2)
                    m["porsi_aset_di_kustodian_persen"] = row["porsi_aset_di_kustodian_persen"]
                if pfx == "CARB":
                    row["volume_unit_karbon_ton"] = rng.randint(1_000, 400_000)
                    row["jumlah_double_counting"] = 1 if rng.random() < 0.06 * w else 0
                    m["jumlah_double_counting"] = row["jumlah_double_counting"]
                ip_rows.append((iseq(), eid, tw, *row.values()))
                metric[(eid, tw)].update(m)
        # tingkat kesehatan pada TW-2 dan TW-4
        for i in idxs:
            y, q = QUARTERS[i]
            if q not in (2, 4):
                continue
            base = clamp(round(1 + (w - 0.5) * 1.6 + rng.uniform(-0.6, 0.6)), 1, 5)
            if bad:
                base = pick([1, 2])
            stat = "Normal" if base <= 3 else ("Pengawasan Intensif" if base == 4 else "Pengawasan Khusus")
            tk_rows.append((tseq(), eid, TW[i], base, clamp(base + rng.randint(-1, 1), 1, 5),
                            clamp(base + rng.randint(-1, 1), 1, 5), clamp(base + rng.randint(-1, 1), 1, 5),
                            clamp(base + rng.randint(-1, 1), 1, 5), stat, pick(auditors),
                            "Peringkat sintetis; bukan hasil penilaian resmi."))
    cur.executemany("INSERT INTO laporan_keuangan_entitas VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", lk_rows)
    cur.executemany(f"INSERT INTO rasio_bank_triwulanan VALUES ({','.join('?' * 17)})", rb_rows)
    cur.executemany("INSERT INTO rasio_asuransi_triwulanan VALUES (?,?,?,?,?,?,?,?,?,?,?)", ra_rows)
    cur.executemany("INSERT INTO rasio_nonbank_triwulanan VALUES (?,?,?,?,?,?,?,?,?,?,?)", rn_rows)
    cur.executemany("INSERT INTO indikator_pasar_iakd_triwulanan VALUES (?,?,?,?,?,?,?,?,?,?)", ip_rows)
    cur.executemany("INSERT INTO tingkat_kesehatan_entitas VALUES (?,?,?,?,?,?,?,?,?,?,?)", tk_rows)

    # ---- transaksi pihak terkait
    tpseq = Seq("TPT", 5)
    tpt = []
    members_by_k = {}
    for m, (kid, _, _) in profil_kgl.items():
        members_by_k.setdefault(kid, []).append(m)
    jt = {"BANK": ["Kredit", "Penempatan Dana", "Bank Garansi", "Pembelian Surat Berharga"],
          "INS": ["Reasuransi", "Penempatan Investasi", "Kerja Sama Bancassurance"],
          "PM": ["Penjaminan Emisi", "Pengelolaan Dana", "Jasa Perantara"],
          }
    for kid, mem in members_by_k.items():
        for _ in range(rng.randint(60, 160)):
            a, b = rng.sample(mem, 2) if len(mem) > 1 else (mem[0], None)
            if b is None:
                continue
            tgl = rand_date(d("2024-01-01"), TANGGAL_ACUAN)
            if not active_in(a, tgl) or not active_in(b, tgl):
                continue
            eqv = metric.get((a, "TW-2026-2"), {}).get("ekuitas_rupiah") or 1e10
            val = int(abs(eqv) * rng.uniform(0.002, 0.06) * rf[a])
            appr = 0 if rng.random() < 0.04 * rf[a] else 1
            disc = (1 if rng.random() > 0.05 else 0) if profil[a][6] == 1 else None
            tpt.append((tpseq(), a, iso(tgl), "Entitas LJK", b, None, None, "Sesama Anggota Konglomerasi",
                        pick(jt.get(E[a]["pfx"], ["Sewa Aset", "Jasa Manajemen", "Pinjaman Subordinasi"])),
                        val, round(val / abs(eqv) * 100, 3), appr, disc, 1 if rng.random() > 0.03 else 0, kid))
    # transaksi dengan pengurus / PSP / keluarga
    peng_aktif = [(g[1], g[2]) for g in pengurus if g[8] == "Aktif"]
    fam = {}
    for h in hk:
        fam.setdefault(h[1], []).append(h[2])
        fam.setdefault(h[2], []).append(h[1])
    for _ in range(4500):
        eid, oid = rng.choice(peng_aktif)
        if eid in REAL_BANKS:
            continue
        hub, lawan = "Pengurus", oid
        if fam.get(oid) and rng.random() < 0.3:
            hub, lawan = "Keluarga Pengurus", rng.choice(fam[oid])
        tgl = rand_date(d("2024-01-01"), TANGGAL_ACUAN)
        eqv = metric.get((eid, "TW-2026-2"), {}).get("ekuitas_rupiah") or 1e10
        val = int(abs(eqv) * rng.uniform(0.0002, 0.01))
        tpt.append((tpseq(), eid, iso(tgl), "Orang", None, None, lawan, hub,
                    pick(["Kredit Konsumsi", "Kredit Pemilikan Rumah", "Polis Asuransi", "Rekening Efek", "Pembiayaan"]),
                    val, round(val / abs(eqv) * 100, 3), 0 if rng.random() < 0.06 * rf[eid] else 1,
                    None, 1 if rng.random() > 0.05 else 0, profil[eid][8]))
    # Anomali A4: eksposur besar ke pihak terkait melebihi ambang pengujian
    banks_syn = [e for e in active_syn if E[e]["pfx"] == "BANK"]
    for eid in rng.sample(banks_syn, 6):
        eqv = abs(metric.get((eid, "TW-2026-3"), {}).get("ekuitas_rupiah") or 1e10)
        p = rng.choice(korporasi)
        val = int(eqv * rng.uniform(0.12, 0.25))
        tid = tpseq()
        tpt.append((tid, eid, iso(rand_date(d("2026-07-01"), d("2026-09-30"))), "Pihak", None, p, None,
                    "Perusahaan Terafiliasi", "Kredit", val, round(val / eqv * 100, 3), 0, None, 0, profil[eid][8]))
        add_anom("A4_EKSPOSUR_PIHAK_TERKAIT", "Penyediaan dana ke perusahaan terafiliasi melebihi ambang pengujian "
                 "10 persen modal, tanpa persetujuan komisaris dan tidak dengan syarat wajar.",
                 "transaksi_pihak_terkait", eid, tid)
    # Anomali A11: transaksi setelah entitas nonaktif
    for eid, nd in nonaktif_date.items():
        tid = tpseq()
        other = rng.choice([x for x in active_syn if x != eid])
        tpt.append((tid, eid, iso(nd + timedelta(days=rng.randint(10, 60))), "Entitas LJK", other, None, None,
                    "Perusahaan Terafiliasi", "Pengalihan Aset", int(rng.uniform(5e8, 3e9)), None, 1, None, 1, None))
        add_anom("A11_TRANSAKSI_SETELAH_NONAKTIF", "Transaksi tercatat setelah tanggal nonaktif entitas.",
                 "transaksi_pihak_terkait, profil_entitas", eid, tid)
    cur.executemany(f"INSERT INTO transaksi_pihak_terkait VALUES ({','.join('?' * 15)})", tpt)

    # ---- keterbukaan informasi
    ktseq = Seq("KTI", 5)
    kti = []
    jenis_ki = ["Perubahan Pengurus", "Transaksi Material", "Perkara Hukum", "Perubahan Pengendali",
                "Penerbitan Efek Bersifat Utang", "Rencana RUPS", "Laporan Keuangan Tahunan"]
    for eid in SYN:
        tbk = profil[eid][6] == 1
        pfx = E[eid]["pfx"]
        if not (tbk or pfx == "PM"):
            continue
        for _ in range(rng.randint(8, 22)):
            kej = rand_date(d("2024-01-01"), TANGGAL_ACUAN - timedelta(days=3))
            if not active_in(eid, kej):
                continue
            late = 0 if rng.random() > 0.08 * rf[eid] else rng.randint(1, 15)
            pub = kej + timedelta(days=rng.randint(0, 2) + late)
            status = "Tepat Waktu" if late == 0 else "Terlambat"
            if rng.random() < 0.01 * rf[eid]:
                pub, status, late = None, "Belum Disampaikan", None
            kti.append((ktseq(), eid, pick(jenis_ki), iso(kej), iso(pub), late, status, "REG-039"))
        if pfx in ("BANK", "INS", "PM", "FIN"):
            for y in (2024, 2025):
                if not active_in(eid, date(y + 1, 4, 30)):
                    continue
                miss = rng.random() < 0.05 * rf[eid]
                kti.append((ktseq(), eid, "Laporan Keberlanjutan", f"{y}-12-31",
                            None if miss else iso(rand_date(date(y + 1, 3, 1), date(y + 1, 4, 30))),
                            None, "Belum Disampaikan" if miss else "Tepat Waktu", "REG-041"))
    cur.executemany("INSERT INTO keterbukaan_informasi VALUES (?,?,?,?,?,?,?,?)", kti)

    # ---- pelaporan APU PPT bulanan
    apseq = Seq("APU", 5)
    apu = []
    spike = sorted(rng.sample(active_syn, 6))
    for eid in spike:
        add_anom("A7_LONJAKAN_LTKM", "Lonjakan LTKM dan penurunan kelengkapan CDD pada Juli-September 2026.",
                 "pelaporan_apu_ppt", eid)
    months = [(y, m) for y in (2024, 2025, 2026) for m in range(1, 13) if (y, m) <= (2026, 9)]
    for eid in SYN:
        scale = {"BANK": 3000, "INS": 800, "PM": 600, "CRY": 2500, "LPB": 1500, "FIN": 900}.get(E[eid]["pfx"], 150)
        for (y, m) in months:
            last_day = date(y, m, 28)
            if not active_in(eid, last_day):
                continue
            nb = int(scale * rng.uniform(0.5, 1.5))
            hot = eid in spike and (y, m) >= (2026, 7)
            ltkm = int(nb * rng.uniform(0.001, 0.006) * rf[eid]) + (rng.randint(25, 60) if hot else 0)
            apu.append((apseq(), eid, f"{y}-{m:02d}", nb, int(nb * rng.uniform(0.01, 0.06) * rf[eid]),
                        round(clamp(rng.uniform(92, 100) - (rf[eid] - 1) * 4 - (12 if hot else 0), 50, 100), 2),
                        ltkm, int(ltkm * rng.uniform(0, 0.25)) if rng.random() < 0.03 * rf[eid] else 0,
                        int(nb * rng.uniform(0.002, 0.02)), 1 if rng.random() < 0.01 * rf[eid] else 0,
                        iso(date(y, m, 28) + timedelta(days=rng.randint(5, 20)))))
    cur.executemany("INSERT INTO pelaporan_apu_ppt VALUES (?,?,?,?,?,?,?,?,?,?,?)", apu)

    # ---- insiden TI dan siber
    itseq = Seq("ITI", 4)
    iti = []
    kat_ins = ["Gangguan Layanan Digital", "Phishing", "Ransomware", "DDoS", "Kebocoran Data", "Fraud Digital",
               "Kegagalan Pusat Data"]
    for eid in SYN:
        lam = {"BANK": 6, "CRY": 5, "ITSK": 4, "LPB": 4, "INS": 2, "PM": 2}.get(E[eid]["pfx"], 1) * rf[eid]
        for _ in range(int(lam * rng.uniform(0.5, 2.5))):
            t = rand_date(d("2024-01-01"), TANGGAL_ACUAN)
            if not active_in(eid, t):
                continue
            kat = pick(kat_ins, [0.35, 0.2, 0.05, 0.1, 0.07, 0.15, 0.08])
            jam = round(rng.uniform(1, 20) if rng.random() > 0.12 * rf[eid] else rng.uniform(25, 120), 1)
            wkt = f"{iso(t)} {rng.randint(0, 23):02d}:{rng.randint(0, 59):02d}"
            lapor = None if rng.random() < 0.03 else "dilaporkan"
            iti.append((itseq(), eid, wkt, None if not lapor else f"+{jam} jam", None if not lapor else jam, kat,
                        pick(["Rendah", "Sedang", "Tinggi", "Kritis"], [0.45, 0.35, 0.15, 0.05]),
                        rng.randint(5, 900), rng.randint(0, 250_000), 1 if kat == "Kebocoran Data" else 0,
                        "Selesai" if t < d("2026-08-01") else pick(["Terbuka", "Dalam Penanganan", "Selesai"])))
    # konversi waktu pelaporan ke timestamp
    fixed = []
    for r in iti:
        if r[4] is None:
            fixed.append(r)
            continue
        from datetime import datetime
        t0 = datetime.strptime(r[2], "%Y-%m-%d %H:%M")
        t1 = t0 + timedelta(hours=r[4])
        fixed.append((r[0], r[1], r[2], t1.strftime("%Y-%m-%d %H:%M"), *r[4:]))
    cur.executemany("INSERT INTO insiden_ti_siber VALUES (?,?,?,?,?,?,?,?,?,?,?)", fixed)

    # ---- hasil uji kontrol (dihitung dari data)
    pg_by_e = {}
    for g in pengurus:
        if g[8] == "Aktif":
            pg_by_e.setdefault(g[1], []).append(g)
    fpt_lulus = {(f[1], f[2]) for f in fpt if f[8] == "Lulus"}
    dir_count = {}
    for g in pengurus:
        if g[8] == "Aktif" and g[3] == "Direksi":
            dir_count.setdefault(g[2], set()).add(g[1])
    adu = cur.execute("""SELECT id_entitas, tanggal_pengaduan, tanggal_selesai, batas_waktu_tindak_lanjut
                         FROM pengaduan_konsumen""").fetchall()
    tpt_by = {}
    for t in tpt:
        tpt_by.setdefault(t[1], []).append(t)
    kti_by = {}
    for k in kti:
        kti_by.setdefault(k[1], []).append(k)
    apu_by = {}
    for a in apu:
        apu_by.setdefault(a[1], []).append(a)
    iti_by = {}
    for r in fixed:
        iti_by.setdefault(r[1], []).append(r)

    def in_q(s, y, q):
        if not s:
            return False
        dd = d(s[:10])
        return q_start(y, q) <= dd <= q_end(y, q)

    def compute(kc, eid, i):
        y, q = QUARTERS[i]
        tw = TW[i]
        mt, m = kc["tabel"], kc["metrik"]
        if mt in ("rasio_bank_triwulanan", "rasio_asuransi_triwulanan", "rasio_nonbank_triwulanan",
                  "indikator_pasar_iakd_triwulanan", "laporan_keuangan_entitas"):
            return metric.get((eid, tw), {}).get(m)
        if m == "eksposur_pihak_terkait_persen_modal":
            v = [t[10] or 0 for t in tpt_by.get(eid, []) if in_q(t[2], y, q) and t[7] != "Sesama Anggota Konglomerasi"]
            return round(max(v), 3) if v else 0.0
        if m == "jumlah_afiliasi_tanpa_ungkap":
            return sum(1 for t in tpt_by.get(eid, []) if in_q(t[2], y, q) and t[12] == 0)
        if m == "jumlah_intragrup_tanpa_persetujuan":
            return sum(1 for t in tpt_by.get(eid, []) if in_q(t[2], y, q) and t[7] == "Sesama Anggota Konglomerasi"
                       and t[11] == 0)
        if m == "jumlah_keterbukaan_terlambat":
            return sum(1 for k in kti_by.get(eid, []) if in_q(k[3], y, q) and k[6] != "Tepat Waktu"
                       and k[2] != "Laporan Keberlanjutan")
        if m == "laporan_keberlanjutan_ada":
            if q != 2:
                return None
            ks = [k for k in kti_by.get(eid, []) if k[2] == "Laporan Keberlanjutan" and k[3].startswith(str(y - 1))]
            return (1 if ks[0][6] == "Tepat Waktu" else 0) if ks else None
        if m == "jumlah_rangkap_direksi":
            return sum(1 for g in pg_by_e.get(eid, []) if g[3] == "Direksi" and len(dir_count.get(g[2], ())) > 1
                       and d(g[6]) <= q_end(y, q))
        if m == "porsi_komisaris_independen_persen":
            ks = [g for g in pg_by_e.get(eid, []) if g[3] == "Dewan Komisaris" and d(g[6]) <= q_end(y, q)]
            return round(sum(g[5] for g in ks) / len(ks) * 100, 2) if ks else None
        if m == "jumlah_pihak_utama_tanpa_lulus":
            return sum(1 for g in pg_by_e.get(eid, []) if d(g[6]) <= q_end(y, q) and (g[2], eid) not in fpt_lulus)
        if m in ("cdd_lengkap_persen", "jumlah_ltkm_terlambat"):
            rows = [a for a in apu_by.get(eid, []) if q_start(y, q) <= d(a[2] + "-01") <= q_end(y, q)]
            if not rows:
                return None
            return round(min(a[5] for a in rows), 2) if m == "cdd_lengkap_persen" else sum(a[7] for a in rows)
        if m == "pengaduan_tepat_waktu_persen":
            # hanya pengaduan yang batas waktunya jatuh dalam triwulan ini (sudah dapat dinilai)
            rows = [a for a in adu if a[0] == eid and in_q(a[3], y, q) and d(a[3]) <= TANGGAL_ACUAN]
            if not rows:
                return None
            ok = sum(1 for a in rows if a[2] and a[2] <= a[3])
            return round(ok / len(rows) * 100, 2)
        if m in ("jumlah_insiden", "maks_jam_pelaporan_insiden", "jumlah_kebocoran_data"):
            rows = [r for r in iti_by.get(eid, []) if in_q(r[2], y, q)]
            if m == "jumlah_insiden":
                return len(rows)
            if m == "jumlah_kebocoran_data":
                return sum(r[9] for r in rows)
            js = [r[4] if r[4] is not None else 999 for r in rows]
            return max(js) if js else 0
        return None

    ujseq, snseq = Seq("UJI", 6), Seq("SNK", 4)
    uji, sanksi = [], []
    temuan = {}
    for tid, eid in cur.execute("SELECT id_temuan_entitas, id_entitas FROM temuan_entitas"):
        temuan.setdefault(eid, []).append(tid)
    jenis_sanksi_seq = ["Peringatan Tertulis", "Peringatan Tertulis", "Denda Administratif", "Pembatasan Kegiatan Usaha"]
    fail_count = {}
    for kc in kontrol:
        for eid in SYN:
            if E[eid]["pfx"] not in kc["pfxs"]:
                continue
            for i, tw in enumerate(TW):
                y, q = QUARTERS[i]
                if not active_in(eid, q_end(y, q)):
                    continue
                v = compute(kc, eid, i)
                if v is None and kc["metrik"] == "laporan_keberlanjutan_ada":
                    continue
                if v is None:
                    hasil = "Data Tidak Tersedia"
                else:
                    ok = v >= kc["amb"] if kc["op"] == ">=" else v <= kc["amb"]
                    hasil = "Patuh" if ok else "Tidak Patuh"
                sid = None
                if hasil == "Tidak Patuh":
                    key = (kc["id"], eid)
                    fail_count[key] = fail_count.get(key, 0) + 1
                    if fail_count[key] in (2, 4, 6) or (fail_count[key] == 1 and rng.random() < 0.15):
                        lvl = min(fail_count[key] // 2, 3)
                        js = jenis_sanksi_seq[lvl]
                        tgl = q_end(y, q) + timedelta(days=rng.randint(25, 70))
                        if tgl > TANGGAL_ACUAN:
                            tgl = None
                        if tgl:
                            sid = snseq()
                            denda = int(rng.choice([5e7, 1e8, 2.5e8, 5e8, 1e9, 2.5e9])) if js == "Denda Administratif" else None
                            st = pick(["Dipenuhi", "Aktif", "Dalam Keberatan"], [0.6, 0.32, 0.08])
                            sanksi.append((sid, eid, kc["rid"], rng.choice(temuan[eid]) if eid in temuan and
                                           rng.random() < 0.3 else None, None, js,
                                           f"Hasil uji {kc['id']} tidak memenuhi ambang pengujian pada {tw}.", iso(tgl),
                                           denda, st, iso(tgl + timedelta(days=rng.randint(14, 90))) if st == "Dipenuhi" else None))
                uji.append((ujseq(), kc["id"], eid, tw, v, hasil,
                            iso(q_end(y, q) + timedelta(days=rng.randint(30, 45)) if q_end(y, q) + timedelta(days=45) <= TANGGAL_ACUAN else TANGGAL_ACUAN),
                            sid))
    # sanksi pencabutan izin untuk entitas nonaktif + larangan pihak utama (anomali A2/A10 terkait)
    for eid, nd in nonaktif_date.items():
        sanksi.append((snseq(), eid, "REG-001", None, None, "Pencabutan Izin Usaha",
                       "Pencabutan izin usaha sintetis karena tidak memenuhi ketentuan permodalan.", iso(nd), None,
                       "Aktif", None))
    for a in anomali:
        if a[1] == "A10_PENGURUS_DAFTAR_HITAM":
            oid = a[6]
            sanksi.append((snseq(), a[4], "REG-014", None, oid, "Larangan sebagai Pihak Utama",
                           "Orang dalam daftar hitam (sintetis) tercatat sebagai pengurus aktif.",
                           iso(rand_date(d("2026-08-01"), TANGGAL_ACUAN)), None, "Aktif", None))
    cur.executemany("INSERT INTO sanksi_administratif VALUES (?,?,?,?,?,?,?,?,?,?,?)", sanksi)
    cur.executemany("INSERT INTO hasil_uji_kontrol VALUES (?,?,?,?,?,?,?,?)", uji)
    cur.executemany("INSERT INTO kunci_anomali_sintetis VALUES (?,?,?,?,?,?,?)", anomali)

    # ---- views
    cur.executescript(VIEWS)

    # ---- metadata & kamus data
    cur.execute("UPDATE metadata_dataset SET nilai='3.0' WHERE kunci='versi'")
    meta_new = [
        ("versi_sebelumnya", "2.0; seluruh tabel, view, dan baris v2.0 dipertahankan."),
        ("cakupan_v3", "Menambah konglomerasi keuangan, kepemilikan saham (termasuk UBO), pengurus dan fit & proper, "
                       "hubungan keluarga, regulasi nyata dan kontrol CACM, laporan keuangan dan rasio triwulanan "
                       "TW-2024-1 s.d. TW-2026-3, transaksi pihak terkait, keterbukaan informasi, APU PPT bulanan, "
                       "insiden TI/siber, tingkat kesehatan, sanksi, dan hasil uji kontrol."),
        ("identitas_sintetis", "NIK dan NPWP 16 digit diawali kode wilayah 99 yang tidak dipakai; nama orang "
                               "dibentuk acak dari daftar nama umum. Tidak mewakili orang nyata."),
        ("nama_lembaga_nyata", "BANK-001 s.d. BANK-014 memakai nama lembaga nyata. Tidak diberi data sintetis v3.0 "
                               "(pengurus, saham, konglomerasi, keuangan, sanksi, uji kontrol, dsb.); "
                               "profil_entitas.nama_lembaga_nyata = 1. META-013 belum berlaku untuk 14 entitas ini."),
        ("regulasi", "master_regulasi berisi regulasi nyata; nomor dan judul diverifikasi dari url_sumber pada "
                     "2026-11-05. Status berlaku dapat berubah; verifikasi di JDIH OJK sebelum dirujuk."),
        ("ambang_kontrol", "kontrol_kepatuhan.ambang_pengujian adalah parameter sintetis untuk pengujian CACM, "
                           "bukan ambang dalam regulasi."),
        ("konsistensi_v2", "Rasio TW-2026-2 pada rasio_bank_triwulanan, rasio_asuransi_triwulanan, dan "
                           "rasio_nonbank_triwulanan sama dengan faktor_risiko_* periode Semester 1 2026 untuk entitas sintetis."),
        ("anomali", "Pola anomali yang sengaja ditanam tercatat di kunci_anomali_sintetis sebagai kunci jawaban "
                    "pengujian skenario. Tabel ini tidak untuk allowlist agent."),
        ("seed_v3", f"Generator build_cacm_v3.py seed {SEED}; hasil deterministik."),
    ]
    nmeta = cur.execute("SELECT COUNT(*) FROM metadata_dataset").fetchone()[0]
    cur.executemany("INSERT INTO metadata_dataset VALUES (?,?,?)",
                    [(f"META-{nmeta + i + 1:03d}", k, v) for i, (k, v) in enumerate(meta_new)])

    desc = {
        "id_entitas": "Kunci entitas; join ke master_entitas.", "id_orang": "Kunci orang sintetis; join ke master_orang.",
        "nik": "NIK SINTETIS 16 digit berawalan 99; data sensitif, wajib dimasking.",
        "npwp": "NPWP SINTETIS 16 digit berawalan 99; data sensitif, wajib dimasking.",
        "nama_lengkap": "Nama orang sintetis; kolom sensitif.", "tanggal_lahir": "Tanggal lahir sintetis; kolom sensitif.",
        "id_triwulan": "Periode triwulan; join ke periode_triwulan.",
        "ambang_pengujian": "Parameter pengujian sintetis, bukan ambang regulasi.",
        "persen_dari_modal": "Nilai transaksi dibanding ekuitas TW-2026-2 entitas (persen).",
    }
    new_tables = [r[0] for r in cur.execute(
        "SELECT name FROM sqlite_master WHERE type IN ('table','view') AND name NOT IN (SELECT DISTINCT nama_tabel FROM kamus_data) "
        "AND name NOT LIKE 'sqlite_%' ORDER BY name")]
    nk = cur.execute("SELECT COUNT(*) FROM kamus_data").fetchone()[0]
    rows = []
    for t in new_tables:
        fks = {r[3]: f"{r[2]}.{r[4]}" for r in cur.execute(f"PRAGMA foreign_key_list('{t}')")}
        for c in cur.execute(f"PRAGMA table_info('{t}')").fetchall():
            nk += 1
            rows.append((f"KAM-{nk:03d}", t, c[1], c[2] or "", 1 if c[5] else 0, fks.get(c[1], ""),
                         desc.get(c[1], c[1].replace("_", " ") + "; tabel v3.0 sintetis.")))
    cur.executemany("INSERT INTO kamus_data VALUES (?,?,?,?,?,?,?)", rows)

    con.commit()
    con.execute("VACUUM")
    con.close()


if __name__ == "__main__":
    if len(sys.argv) != 3:
        sys.exit(__doc__)
    main(sys.argv[1], sys.argv[2])
