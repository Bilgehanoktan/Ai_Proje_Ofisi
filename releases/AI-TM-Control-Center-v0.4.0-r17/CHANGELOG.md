# Development catalog

## v0.4.0-r17 — Intelligent Router

- R13 ajan gözlemi, R15 kaynak uygunluğu ve R16 insan onaylı kuyruk tek görev akışında birleştirildi.
- Aday gerekçeleri, model kaynağı ve karar görevle birlikte saklanır.
- Gerçek bulut ve otomatik gönderim kapalı. Yerel sabit test ve bulut simülasyonu korunur.

## v0.4.0-r16 — Merkezi Task Manager

- Kalıcı görev, onay, öncelik, bağımlılık, rezervasyon ve sonuç defteri.
- Sabit yerel doğrulama ve gerçek gönderimsiz bulut simülasyonu.
- Idempotent oluşturma, atomik sahiplenme, güvenli iptal, zaman aşımı ve ayrı yeniden onay.

## v0.4.0-r15 — Birleşik kaynak yönetimi ve sağlamlaştırma

- Ortak kaynak kataloğu, kota güncelliği, reset, kaynak geçmişi ve rezervasyon görünümü eklendi.
- GPU kanıtı V1 sözleşmesi tam model ve görev referansı doğrulaması gerektirir. Eksik rapor reddedilir.
- Sağlayıcı okumaları sınırlı arka plan işçilerine taşındı. Kota, görev ve polling yazımları serileştirildi.
- Güncel Windows test kanıtı, kabul kaydı ve SHA-256 manifesti yenilendi.

## v0.4.0-r14 — Native telemetri tanısı ve DeepSeek önizlemesi

- Native hook kurulumu ve boş olay listesi ajan ekranında görünür. Güvenilir, taze native model alanı varsa kullanılır.
- DeepSeek Inference Center son GPU pilotunu, hız, bellek ve cihaz yerleşimini gösterir.
- Serbest prompt, model, GPU, token sınırı ve temperature yerel önizleme akışına alındı. Gerçek bulut gönderimi kapalı.
- Güncel test kanıtı, README, SHA-256 manifesti ve kabul dokümanı yenilendi.

## v0.4.0-r13 — Live Agent Manager

- Codex ve Antigravity için ayrı canlı ajan ekranı eklendi. Terminal bağlantısı ve görev durumu ayrı alanlarda gösterilir.
- 15 saniyelik salt okunur yenileme, terminal gözlemi, native kanıt alanları, kota ve durum geçmişi eklendi.
- Kullanılabilir native kayıt olmadığında görev durumu UNKNOWN kalır. Belirsiz, eski veya başka terminale ait sinyaller sınıflandırılmaz.
- Kaggle ekranı ve R12 kabul geçmişi korundu. Bulut yürütme ve otomatik gönderim kapalı.

## v0.4.0-r12 — Kaggle Compute Center

- GPU ve TPU kotaları, ölçüm zamanı, aktif görevler, TPU pilot sonucu ve Kaggle hesaplama geçmişi için ayrı görünüm eklendi.
- Kurulu Bridge ve Kaggle CLI kullanılıyor. Bulut yürütme ve otomatik gönderim kapalı.
- Kaggle görünümü, gönderim kilidi, kısmi hata ve TPU kanıtı için testler eklendi.
- Sürüm paketi dosya manifesti ve SHA-256 doğrulaması eklendi.

## v0.4.0-r11 — consolidated pilot
- R10B real provider quota write accepted from user's browser evidence: `manager_written=true`, eligible profile count 1.
- R10C Antigravity automation deferred due to consumer-plan restrictions; native manual usage remains available.
- R11A time-limited Codex quota polling: explicit session consent, immediate first read, ten-minute interval, one-hour maximum initiation window, stop, stop-on-error, memory-only email.
- R11B browser-to-existing R08A fixed local smoke dispatcher: approval, dependency verification, ledger evidence, duplicate and unresolved task guards.
- Prior 60 regression tests + 16 new tests = 76 passing on Linux. No Windows acceptance claim.
- No arbitrary shell command, cloud prompt, credit purchase, account rotation or Antigravity automated query. Existing Manager, Registry and Dispatcher sources unchanged.

