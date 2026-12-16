# Pemetaan persyaratan terhadap hasil

Acuan implementasi `prompt.md` pada 16 Desember 2026. [Keterangan uji](testing-report.md) membedakan data digital yang dibaca langsung, prediksi yang disimulasikan, dan dependensi yang belum tersedia.

## Cakupan teknis

| Bagian | Bukti implementasi | Batas |
| --- | --- | --- |
| 1 sampai 4 | [Audit](README.md) dan penelaahan OCR-Agent | Tidak mereplikasi pelatihan atau angka makalah |
| 5 sampai 9 | [ADR 0007](../architecture-decisions/0007-ocr-adaptif.md), `app/ingest_worker.py`, `app/agentic/graph.py` | Satu graf setelah ekstraksi. Tahap awal tetap di worker. |
| 10 dan 11 | `contracts.py`, `observation.py` dan `normalization.py` | Metadata bertipe, bukti dipisah. Pengamatan terbatas pada sinyal yang disediakan pembaca. |
| 12 sampai 14 | `language.py`, `normalization.py`, registri sertifikat | Aturan dua bahasa, cakupan label terbatas. Bahasa blok bebas dan deteksi statistik belum tersedia. |
| 15 sampai 18 | `tools.py`, `policy.py`, `graph.py` dan `reporting.py` | Pemilihan deterministik dan memori per proses. Model pemilih terlatih belum diaktifkan. |
| 19 sampai 22 | `app/ocr.py`, `app/extractors.py`, `app/region_reading.py`, `app/agentic/tools.py` | Pemulihan adaptif khusus NIK KTP. KK, NPWP dan sertifikat memakai pembacaan lama dengan pemeriksaan tambahan. Tabel rumit dan skema internasional penuh masih terbatas. |
| 23 dan 24 | `diagnose`, `compare`, `stopping_reason`, `apply_decision` | Kualitas berupa aturan validasi dan manfaat kandidat. Batas waktu berlaku di fase adaptif. |
| 25 | `app/vlm_adapter.py` dan `local_reader` | Eksperimental, opt-in, tanpa pemuatan server. Belum diuji dengan bobot dan server visual. |
| 26 sampai 28 | `app/ml_loop.py` serta `app/learning/` | Kalibrasi luring pada data sintetis. Pemilih strategi, manfaat, risiko tinjauan, optimasi parameter baru serta registrasi kebijakan memerlukan data dan persetujuan. |
| 29 sampai 31 | `app/routes/review.py`, `app/routes/agentic.py`, `0011_agent_runs.py` | Riwayat versi aktif dan kandidat terbatas izin. Tindak lanjut dicatat tanpa pengiriman eksternal. |
| 32 | `web/src/components/AgentProcessing.tsx`, halaman dokumen, tinjauan dan AutoML | Build berhasil. Verifikasi di browser dan penerjemahan semua layar lama belum selesai. |
| 33 dan 34 | `scripts/benchmark_agentic.py` dan `scripts/reading_benchmark/agent_metrics.py` | E0 sampai E5 digital terukur. E6 dan E7 tidak tersedia. CER, WER, risiko produksi serta sumber daya perangkat belum terukur. |
| 35 dan 36 | Matriks di bawah, `app/config.py`, `.env.example` | Empat mode diuji. Tidak ada perubahan konfigurasi operasional. |
| 37 sampai 40 | [Rencana](../implementation-plan.md), [desain](design.md), [hasil](testing-report.md), [laporan](README.md) | Tahap validasi hasil pindai dan pembelajaran nyata masih terbuka. |

## Empat puluh skenario uji

Nama tes disingkat sesuai fungsi Python di bawah `tests/`. Kecuali ditandai terbatas, tes terkait berhasil. Tes yang memakai tiruan tidak mengukur mutu pengenalan model.

| Nomor | Perilaku | Bukti dan kondisi |
| --- | --- | --- |
| 1 | Teks digital melewati OCR | `agentic/test_graph.py`, `test_mixed_pdf_renders_only_the_scan_and_retries_gpu_oom_on_cpu` serta 60 PDF digital |
| 2 | Pindai memicu OCR | Tes PDF campuran yang sama. Rendering asli, prediksi tiruan. Pengujian dengan bobot masih tertahan. |
| 3, 4, 5, 6 | Indonesia, Inggris, campuran dan tidak diketahui | `bilingual/test_language.py`, `test_languages` dan hasil per bahasa |
| 7, 8, 9 | Tanggal Indonesia, Inggris dan ambigu | `test_dates` dan `test_aliases_identifiers_and_conflicting_values` |
| 10, 11 | Nominal lokal dan internasional | `test_financial_values` dan `test_physical_units_are_not_ambiguous_currency` |
| 12 | Nol di depan | `test_aliases_identifiers_and_conflicting_values` dan integrasi kandidat rekening |
| 13, 14 | Pemulihan terarah dan larangan menebak | `test_recovery_is_protected_and_never_autofills_identifier`, `test_incomplete_or_substituted_digits_cannot_recover` serta `test_region_adapter_uses_only_bounded_pixels_and_no_nested_preprocessing` |
| 15 | Hubungan anggota KK | `test_ocr_and_extractors.py`, `test_kk_extractor_keeps_same_row_association_including_wrapped_names` dan `test_kk_inferred_digits_never_treated_as_verified_evidence`. Manifest khusus 61 belum tersedia. |
| 16 | Kontras rendah | `test_recovery_is_protected_and_never_autofills_identifier` memilih wilayah dengan perbaikan kontras |
| 17 | Tidak mengulangi langkah gagal | `test_no_guess_or_repeated_ineffective_action_and_safe_exception` |
| 18, 19 | Alat tidak tersedia dan model hilang | `test_no_models_or_learned_policy_cannot_trigger_an_unapproved_tool` dan `test_missing_model_and_cache_resume` |
| 20 | Memori GPU habis | `test_mixed_pdf_renders_only_the_scan_and_retries_gpu_oom_on_cpu` menggunakan dua pembaca tiruan |
| 21 | Konflik | `test_conflicting_valid_identifier_cannot_replace_existing_data`, `test_local_visual_output_stays_out_of_suggestions_even_on_conflict` |
| 22 | Pertahankan hasil kuat | `test_transient_retry_is_bounded_and_a_previous_stronger_value_survives` |
| 23 | Aturan kritis | `test_zero_budget_does_not_turn_invalid_into_accepted` dan `test_two_identity_pages_never_transfer_a_number_to_each_other` |
| 24 | Batas waktu | `test_disabled_unavailable_cancelled_missing_evidence_and_timeout` mengabaikan hasil terlambat |
| 25 | Pembatalan | `agentic/test_worker_api.py`, `test_cancel_before_claim_and_during_inspection` |
| 26 | Lanjut setelah gangguan | `test_missing_model_and_cache_resume` menggunakan PostgreSQL dan kegagalan terkendali |
| 27, 28 | Publikasi tunggal dan OFF | `test_off_equals_shadow_and_duplicate_does_not_republish` serta `test_assisted_roundtrip_with_idempotency_and_scope` |
| 29 | Tenant | Uji integrasi API, akses langsung dengan RLS dan kueri label tenant lain |
| 30, 31 | Log dan checkpoint | Tes penanda sintetis di graf, log dan blob tersimpan. Checkpoint graf dinonaktifkan dan halaman tetap terenkripsi. |
| 32 | Instruksi dalam dokumen | Teks instruksi palsu pada fixture graf tidak mengubah pilihan alat tertutup |
| 33 | Pembaca visual tidak tersedia | `test_no_models_or_learned_policy_cannot_trigger_an_unapproved_tool` |
| 34 | Koreksi manusia menghasilkan label | `test_review_creates_one_scoped_outcome_for_original_prediction` memakai dua verifikasi dan hanya satu label awal |
| 35 | Pemisahan grup | `learning/test_calibration.py`, `test_calibration_uses_reviewed_groups_and_never_deploys` |
| 36 | Pembanding tidak menimpa hasil | Kesetaraan OFF dan SHADOW serta `test_shadow_storage_failure_keeps_baseline_publication` |
| 37 | Kebijakan tanpa persetujuan | `test_no_models_or_learned_policy_cannot_trigger_an_unapproved_tool` |
| 38 | Kembali ke perilaku awal | Kesetaraan jalur OFF diuji. Siklus ambang lama diuji di `test_ml_loop_and_npwp.py`. Belum ada artefak kebijakan adaptif terlatih untuk diuji pemulihan versinya. |
| 39 | Terminasi | Tes batas nol, stagnasi, galat sementara, waktu habis dan `test_shared_budget_includes_existing_ktp_recovery` |
| 40 | Transformasi koordinat | Proyeksi invers pada tes pemulihan dan transformasi hasil render PDF campuran. Keselarasan pindai dengan model asli belum diverifikasi. |
