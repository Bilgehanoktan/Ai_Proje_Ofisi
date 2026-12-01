# AI Proje Ofisi — Üretim İşletim ve Operasyon Rehberi

- Canonical workspace: `E:\Projeler\Ai_Proje_Ofisi`
- Son güncelleme: 2026-11-29
- Kapsam: PostgreSQL 18.6 (`001..089`), en az yetkili servis rolleri (`aipof_owner_auth`, `aipof_http_kernel`, `aipof_catalog_087`, `aipof_research_readback`), `OWNER_AUTH` anahtar/oturum rotasyonu, `r65_spawn_linux.c` cgroup v2 delegasyonu, `AutonomousWorkerDaemon` ve yedek/kurtarma.

## 1. Veritabanı Kurulumu ve Migration Sırası (`001..089`)
- Resmî sıralama ve SHA256 pinleri: `database/assembly/assembly.json`.
- Pinli SQL dosyaları kaynak olarak tutulur. Assembly otomatik çalışmaz.
- Temiz kurulum doğrulaması:
  ```bash
  PYTHONPATH=. python3 -B scripts/verification/verify_087_migration_pg.py
  ```
- Beklenen sonuç: 4 yeni `087` tablosu (`catalog_entries`, `memory_promotions`, `work_template_validations`, `external_effect_ledger`) `FORCE ROW LEVEL SECURITY` aktif, `disabled_user_triggers = 0`, E0 tabloları değişmez.
- Kat 01 için ayrıca `persistent_upgrade_088_to_089_office_restart` ve `office_bridge_binding_readback_after_restart` değerleri true olmalı. Betik geçici kümede çalışır. Üretim yükseltmesi ve canlı supervisor kabulü ayrı kaydedilir.

## 2. Native C Başlatıcı (`r65_spawn_linux.c`) ve cgroup v2 Delegasyonu
- Derleme (sıfır uyarı zorunlu):
  ```bash
  gcc -Wall -Wextra -Werror -O2 -shared -fPIC \
    -o /opt/aipof/lib/r65_spawn_linux.so \
    product/backend/native/linux/r65_spawn_linux.c
  ```
- Non-root servis kullanıcısı için delegated cgroup v2 leaf oluşturun ve servis PID'ini ortak ata cgroup içine yerleştirin.
- Doğrulama:
  ```bash
  AIPOF_CGROUP_PATH=/sys/fs/cgroup/aipof_eval/worker \
    python3 -B scripts/verification/verify_mgt01_native_launcher.py
  ```

## 3. Yedekleme, Restore ve Saat Dönemi Kurtarma (MOD-015)
1. Fiziksel yedek: `pg_basebackup` + `pg_verifybackup`.
2. Restore sonrası **eski saat dönemi (`clock_epoch`) geçersizleştirilir**, eski oturumlar ve stale örnekler reddedilir, yeni `host_boot_id` ile taze saat dönemi ve en az 2 örnek aktive edilir.
3. Tatbikat betikleri:
   - `scripts/verification/verify_disposable_restore.py`
   - `scripts/verification/verify_restore_epoch_retirement.py`

## 4. `OWNER_AUTH` Anahtar & Oturum Rotasyonu
- Gizli anahtar materyali veritabanı dışında `0600` izinli dizinde saklanır; hiçbir sır depoya veya loglara yazılmaz.
- Oturum iptali/rotasyonu `086_APPLICATION_OWNER_AUTH_RECOVERY_V1.sql` fonksiyonları (`REVOKE_SESSION`, `RECOVER_ROTATE_SESSIONS`) ile least-privilege `aipof_owner_auth` rolünden çalıştırılır.

## 5. Otonom Worker Daemon ve Canlı API Uçları
- Otonom döngü: `company_os.runtime.worker_daemon.AutonomousWorkerDaemon` (`max_consecutive_errors` devre kesici ile fail-closed durur).
- Salt-okunur tenant-scoped API uçları (`company_os.api.http.app.make_wsgi_app`):
  - `GET /api/status`
  - `GET /api/work-types`
  - `GET /api/events?tenant_id=<uuid>` (SSE)
  - `GET /api/catalog?tenant_id=<uuid>`
  - `GET /api/memory-promotions?tenant_id=<uuid>`
  - `GET /api/external-effects?tenant_id=<uuid>`

## 001–088 Kalıcı PostgreSQL Kurulumu ve Yükseltme Provası

25 Kasım 2026 koşusunda `scripts/verification/verify_087_migration_pg.py` pinli `001–088` assembly sırasını hem geçici rollback kontrolünde hem de kalıcı `001–087` `COMMIT` + `087 → 088` yükseltme `COMMIT` + PostgreSQL soğuk restart sonrası readback kontrolünde doğruladı (`rls_087=4`, `rls_088_after=2`, `disabled_user_triggers=0`, `10 tenant × 20 = 200` çoklu tenant katalog yük testi PASS). En az yetkili `aipof_catalog_087` ve `aipof_research_readback` servis rolleri `pg_ident.conf` (`aipof_local`) ve `pg_service.conf` üzerinde etkinleştirildi.

## 6. Üretim Systemd Birimleri ve Kalıcı SSE Replay
- Worker servisi: `ops/systemd/aipof-worker.service` (`/etc/systemd/system/` altına kopyalayıp `systemctl enable --now aipof-worker.service`).
- Zamanlanmış yedekleme: `ops/systemd/aipof-backup.service` ve `ops/systemd/aipof-backup.timer` (`systemctl enable --now aipof-backup.timer`).
- Kalıcı SSE Replay: `OfficeEventReplay(..., journal_path=Path("/var/lib/aipof/sse_replay.jsonl"))` ile sunucu yeniden başlatmalarında `Last-Event-ID` sürekliliği korunur.

## 7. Uzak Üretim Sunucusu Preflight, Harici HTTPS Allowlist ve 087 Katalog Profilleri
- Harici uzak üretim Linux sunucusuna kurulum yapılacağı zaman onaylı SSH host takma adı (`--remote-ssh-host`) ve izinli harici HTTPS domain listesi (`--allowed-https-domains`) ile preflight doğrulaması çalıştırılır:
  ```bash
  python3 -B scripts/operations/start_office_local.py \
    --remote-ssh-host aipof-prod-01 \
    --allowed-https-domains "docs.example.org,mevzuat.gov.tr" \
    --check-only
  ```
- Bu çağrı uzak komut planını yazdırır. Hedef sunucuya bağlantı ve komut yürütmesi operatör tarafından ayrı olarak doğrulanır.
- İzinli domain listesi tanımlandığında `OBLIGATION` HTTPS okuyucusu ve `MOD-014` dış webhook/bütçe koordinatörü yalnızca bu listedeki tam alan adlarına (`https://`) izin verir; liste dışındaki tüm harici hostlar `OBLIGATION_EXTERNAL_HOST_NOT_ALLOWED` / `EXTERNAL_HOST_NOT_ALLOWED` ile fail-closed reddedilir.
- `087` kataloğu (`company.catalog_entries`, `FORCE RLS`) `Extensions087Store.seed_default_catalog_profiles(tenant_id)` ile 4 rol kartı (`EXP-01`, `EXP-02`, `MGR-01`, `QA-01`), 4 beceri kartı (`SKILL-PATCH-ATOMIC-01`, `SKILL-RESEARCH-READBACK-01`, `SKILL-XLSX-AUDIT-01`, `SKILL-OBLIGATION-EXTRACT-01`) ve 3 yerel Ollama model profilini (`qwen2.5-coder:3b`, `qwen2.5-coder:7b`, `llama3.2:3b`) SHA-256 özet pinleriyle idempotent olarak tohumlar.
- Oracle Cloud Always Free (`VM.Standard.A1.Flex` ARM64 / `x86_64`) kurulumu için [ORACLE_CLOUD_KURULUM_REHBERI.md](ORACLE_CLOUD_KURULUM_REHBERI.md), yerelden SSH önkontrolü için `scripts/operations/check_remote_ssh_ready.py` ve sunucu kurulum betiği için `scripts/operations/bootstrap_oracle_ubuntu.sh` kullanılır.
