# Oracle Cloud Always Free Kurulum Rehberi

- **Canonical workspace:** `E:\Projeler\Ai_Proje_Ofisi`
- **Hedef VM:** Oracle Cloud Always Free — `VM.Standard.A1.Flex` (`aarch64` / ARM64, 4 OCPU, 24 GB RAM, 200 GB disk, Ubuntu 24.04 LTS)

## 1. Neden `VM.Standard.A1.Flex` (ARM64)?
- `product/backend/native/linux/r65_spawn_linux.c` hem `x86_64` (`AUDIT_ARCH_X86_64`) hem `aarch64` (`AUDIT_ARCH_AARCH64`) mimarilerini doğrudan destekler.
- 24 GB RAM sayesinde aynı sunucuda `PostgreSQL 18.6 (001–089)`, `AutonomousWorkerDaemon`, `pg_basebackup` ve CPU üzerinden yerel **Ollama (`qwen2.5-coder:7b`)** birlikte çalışabilir.

## 2. Hesap ve Kapasite İpucu
- Oracle Cloud kayıt sırasında fiziksel kart doğrulaması ister (Always Free sınırlarında ücret kesilmez).
- `Out of host capacity` hatası alırsanız daha sakin bir Avrupa bölgesi seçebilir veya Pay-As-You-Go yükseltmesiyle (Always Free sınırları içinde kalarak ve \$1 bütçe alarmı koyarak) A1.Flex kapasitesine hemen erişebilirsiniz.

## 3. Ağ Güvenliği (Yalnız SSH Açık)
- VCN Security List içinde internete **yalnızca `TCP 22` (SSH)** portunu açın (mümkünse kendi IP'nizle sınırlayın).
- `8765` (Ofis UI), `55490` (PostgreSQL) ve `11434` (Ollama) portlarını **asla** internete açmayın; tümü `127.0.0.1` / Unix socket üzerinde kalır.
- Ofis arayüzüne kendi bilgisayarınızdan güvenli SSH tüneliyle bağlanın:
  ```powershell
  ssh -L 8765:127.0.0.1:8765 aipof-oracle-01
  ```

## 4. `C:\Users\BİLGEHAN\.ssh\config` Ayarı
Oracle VM oluşturulduktan ve özel anahtarınızı `C:\Users\BİLGEHAN\.ssh\oracle_aipof.key` konumuna kaydettikten sonra `~/.ssh/config` dosyasına şu bloğu ekleyin:
```sshconfig
Host aipof-oracle-01
  HostName <ORACLE_PUBLIC_IP>
  User ubuntu
  IdentityFile C:/Users/BİLGEHAN/.ssh/oracle_aipof.key
  IdentitiesOnly yes
```

## 5. Önkontrol ve Otomatik Kurulum Komutları
Yerelden SSH erişimini ve preflight planını doğrulayın:
```powershell
C:\Python314\python.exe -B scripts/operations/check_remote_ssh_ready.py `
  --ssh-host aipof-oracle-01 `
  --allowed-https-domains "mevzuat.gov.tr" `
  --probe-ssh
```
Ardından uzak sunucuda temel kurulumu (PostgreSQL 18, `gcc`, `aipof-dbtest`, `r65_spawn_linux.so`, cgroup v2 ve loopback Ollama) çalıştırın:
```bash
sudo bash /opt/aipof/scripts/operations/bootstrap_oracle_ubuntu.sh --with-ollama
```
Son olarak `docs/operations/PRODUCTION_RUNBOOK.md` içindeki `001..089` doğrulama ve `systemd` adımlarını çalıştırın.
