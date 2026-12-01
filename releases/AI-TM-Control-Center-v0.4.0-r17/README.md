# AI-TM Control Center v0.4.0-r17

Yönetim ekranındaki **Live Agent Manager**, iki kayıtlı ajanı, doğrulanmış
terminal bağlantılarını, native görev kanıtını, kota kaydını ve olay
geçmişini gösterir. Açık ekran 15 saniyede bir salt okunur yenilenir.
Canlı model kimliği ve native görev alanları ancak kaynak kanıtıyla
doldurulur. Profilde tanımlı model ailesi ayrı bir alandır.

DeepSeek Inference Center, mevcut GPU pilotunun yanıtını, hızını, bellek
tepe tahsisini ve cihaz yerleşimini gösterir. Model, kaynak, token sınırı,
temperature ve serbest prompt yerel önizlemeye alınabilir. Önizleme onayı
bulut gönderimi başlatmaz. Yalnız kurulu Bridge'in son GPU pilotu görüntülenir.

Yönetimdeki **Birleşik Kaynak Yönetimi**, Codex, Antigravity, Kaggle GPU/TPU
ve tanımlı yerel kaynakların güncel ve eski kotalarını gösterir. Kota
kartında ölçüm ve reset zamanları, kaynak, uygunluk ve var olan rezervasyon
sayısı yer alır. Sağlayıcı okumaları arka planda paylaşılır. İlk yüklemede
veya eski veride ekran durum bildirir. Yeni rezervasyon ve bulut gönderimi kapalı.

**Merkezi Task Manager** görevleri SQLite defterinde saklar. Görevi
oluştur, açıkça onayla ve sıradaki uygun görevi manuel yürüt. Yerel hedef
sabit SHA-256 kontrolünü çalıştırır. Ajan ve Kaggle hedefleri simülasyondur.
Defter ilk kullanıcı yazımında çalışma zamanı kökünde oluşur. Canlı görev
gönderimi ve otomatik dağıtım kapalı. [R16 kabul kaydı](R16-KABUL.md).

**Intelligent Router** görev ekranında görev türünü kaynak kataloğu ve
native ajan gözlemleriyle eşleştirir. Uygun hedef seçildiğinde karar aynı
SQLite defterine yazılır ve insan onayı bekler. Ajan ve bulut yürütmesi
simülasyon olarak kalır. [R17 kabul kaydı](R17-KABUL.md).

R17 kurulumu aşağıdaki ayrı klasör ve SHA-256 adımlarını kullanır. Mevcut
Kaggle ya da cmux kurulumu için yeniden kurulum gerekmez.
R15 kanıtları [R15 kabul kaydında](R15-KABUL.md). R14 geçmişi [R14 kabul kaydında](R14-KABUL.md). Önceki sürüm [R13 kabul kaydında](R13-KABUL.md).

R12, mevcut Kaggle Compute Bridge’i Control Center’a bağlar. Yönetim ekranındaki
**Kaggle Compute Center** bağlantısından GPU ve TPU kotaları, ölçüm zamanı,
aktif görevler, hesaplama geçmişi ve son TPU pilotunun sonucu görülebilir.
Gönder düğmesi kapalıdır. Panelin Kaggle iş gönderme rotası yoktur.

## Paket kurulumu ve doğrulama

1. ZIP arşivinin SHA-256 değerini yanındaki `.sha256` dosyasıyla karşılaştır.
2. Paketi ayrı bir klasöre aç ve `py -B verify_package.py` çalıştır.
3. Mevcut Manager, Registry ve Dispatcher klasörlerinin kardeşi olarak açtıysan
   `py -B control_center.py --acceptance` ile yerel veriyi kontrol et.
   Başka bir konumdan çalıştırıyorsan komuta `--runtime-root "%USERPROFILE%\AI-Tools"`
   ekle. Başlatma için aynı parametreyi `Start-Control-Center.cmd` komutuna ver.
4. Mevcut Bridge çalışır durumda olmalı. R12, Windows PowerShell profilindeki
   sabit `cmux-kaggle` WSL çağrısından dağıtım ve komut yolunu okur.
   Kaggle hesabını, CLI’ı veya Bridge’i yeniden kurman gerekmez.

Panel açıkken 60 saniyede bir veri yenilenir. Kota ölçümü her başarılı okumada
UTC olarak zamanlanır. Sağlayıcının kota yenileme zamanı GPU ve TPU kartlarında
ayrıca görünür. Arayüz son pilot ve en çok sekiz ek kayıt için güncel durum
sorgular. Diğer kayıtların son çalıştırma tarihi Kaggle listesinden gelir.
Pilot raporu panelde özetlenir. Diğer işlerin sonuçları kendi Kaggle çıktı
sayfasından açılır. Bölüm hataları ve eksik değerler ekranda ayrı gösterilir.

Kontrol sonuçları ve açık işler [R12 kabul kaydında](R12-KABUL.md).

## R11'den devralınan yönetim akışı

Consolidated next milestone after R10B live provider quota write. Existing Token Manager, Registry RC2 and R08A dispatcher sources and databases remain in their existing sibling folders. No migration, cloud prompt or account rotation is implemented.

## Start
1. Verify archive SHA-256, extract to a new sibling folder under AI-Tools, verify manifest files, run `py -B -m unittest -v` and `py -B control_center.py --acceptance`.
2. Close the **old dashboard server console only** (not the WSL server, Codex or Antigravity). Do not run multiple quota-writing panels simultaneously. Double-click `Start-Control-Center.cmd`.
3. Under **Codex · süreli otomatik kota takibi**, enter the expected ChatGPT Plus email, explicitly approve and click start. The first read is immediate. Subsequent reads are scheduled 600 seconds after the previous read completes; no new reads are started after 3600 seconds. A read already in progress can finish after expiration. Stop from the management screen or close the server console. Closing just the browser tab does not stop polling. The email is retained in process memory only until stop/failure/expiry. No password or API key is required. The panel does not persist this approval across restarts.
4. Use the monitoring page to view the status; it refreshes every 30 seconds. Any provider or database error stops automatic polling without retry. The old measurement retains its original timestamp and ordinary TTL. Stop polling before a manual Codex write. Antigravity remains manual; use official native `/usage`, not a wrapped automated quota call. Google consumer plans do not support third-party headless wrappers or a public consumer quota API (official FAQ and Google AI developer forum clarification, checked 2026-12-01).
5. **Yerel görev çalıştır** runs only the existing R08A fixed echo smoke test in the accepted smoke workspace. Explicit approval is required. The original task ledger stores evidence. A reused task ID, unresolved task, dependency mismatch, absent DB or missing evidence is rejected. A timeout can leave the outcome uncertain: inspect the task ledger; do not resubmit. No arbitrary command execution or model dispatch is exposed.

## Test kanıtı ve sınırlar

R17 Windows kabulünde 109 devralınan ve 5 yeni test geçti.
Güncel çalıştırma kaydı `test-results.txt` dosyasındadır.
Canlı native telemetri ve 4-bit çalışma zamanı metrikleri henüz açık kabul maddeleridir.

### R11 tarihsel bağlamı
R11 tarihsel kanıtı · 76 tests passed in the development Linux environment: 60 existing tests and 16 new tests (mock provider, temporary SQLite DBs, HTTP routes, polling lifetime and local task validation). Windows live acceptance and the actual scheduled second quota read and browser local execution remain pending. The HTTP server is single-threaded; it can be temporarily unresponsive during a provider or local task call. The dashboard remains bound to loopback, with private URL, Host/Origin/CSRF checks, and bounded request bodies. Do not share the private URL. No credit policy verification, real token measurement, Codex cloud task dispatch, parallel execution, Ollama integration or OS integration is included. A valid quota record is not task authorization. Older accepted packages are preserved. One panel writer at a time is the pilot operating requirement.
