BEGIN;

CREATE VIEW IF NOT EXISTS v_indikator_hubungan_keluarga AS
SELECT
    hk.id_hubungan,
    hk.jenis_hubungan,
    p1.id_entitas AS id_entitas_1,
    e1.nama_entitas AS nama_entitas_1,
    p1.jabatan AS jabatan_1,
    p1.status_jabatan AS status_jabatan_1,
    p2.id_entitas AS id_entitas_2,
    e2.nama_entitas AS nama_entitas_2,
    p2.jabatan AS jabatan_2,
    p2.status_jabatan AS status_jabatan_2,
    CASE WHEN p1.id_entitas = p2.id_entitas
        THEN 'Entitas sama'
        ELSE 'Lintas entitas'
    END AS lingkup_entitas
FROM hubungan_keluarga AS hk
JOIN pengurus_entitas AS p1 ON p1.id_orang = hk.id_orang_1
JOIN pengurus_entitas AS p2 ON p2.id_orang = hk.id_orang_2
JOIN master_entitas AS e1 ON e1.id_entitas = p1.id_entitas
JOIN master_entitas AS e2 ON e2.id_entitas = p2.id_entitas;

SELECT id_hubungan FROM v_indikator_hubungan_keluarga LIMIT 0;

COMMIT;
