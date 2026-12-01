# AI-TM Control Center R15 kabul kaydı

**Tarih** 2026-12-01  
**Kaynak** Windows, WSL, kurulu Compute Bridge ve Edge.

## R15A · Birleşik kaynak yönetimi

Yedi kaynak tanımı Codex, Antigravity, Kaggle GPU, Kaggle TPU ve henüz ölçülmeyen Ollama profilini kapsar. Ekran geçerli kalan kotayı son kayıtlı değer, ölçüm, reset, yöntem ve kaynak durumundan ayrı gösterir. Ajan kotaları mevcut Manager'ın zaman ve rezerv politikasını kullanır. Kaggle ölçümü güncel önbellek, geçerli zaman ve geçilmemiş reset gerektirir. Codex'in süreli App Server akışı ve Antigravity'nin manuel ölçümü korunur.

Ajan kota geçmişi mevcut SQLite olaylarından salt okunur alınır. Kaggle geçmişi servis sürecindeki son 60 ölçümle sınırlıdır ve yeniden başlatmada sıfırlanır. Kaynak rezervasyonu için salt okunur uygunluk modeli kaynak, birim ve mevcut kapasiteyi kullanır. Var olan Manager rezervasyon sayısı gösterilir. İleride gerçek rezervasyon için benzersiz iş kimliği, ölçüm sürümü, miktar, sona erme ve durum aynı atomik işlemde tutulmalı. R15 rezervasyon yazımı ve bulut gönderimi kapalıdır.

## R15B · GPU kanıtı

[GPU kanıt sözleşmesi V1](GPU-EVIDENCE-V1.md) uygulanır. Eksik, çelişkili veya yanlış işe bağlı raporlar reddedilir. Rapor referansı tamamlanmış Bridge durumuyla eşleşmelidir. Son pilotun özgün raporu değişmedi. Mevcut pilotun verisi UNVERIFIED_LEGACY olarak gösterilir. Cihaz yerleşimi ve tepe bellek gösterilir. Gerçek GPU yoğunluğu ölçümü ve V1 çalışma zamanı 4-bit kanıtı BLOCKED. Yeni iş başlatılmadı.

## R15C · HTTP eşzamanlılığı

Loopback sunucusunda en çok 12 HTTP iş parçacığı ve dört sağlayıcı okuyucu işçisi vardır. Kaggle ve cmux okuma alanları birbirinden bağımsızdır. Aynı alanın işleri seri, aynı okuma anahtarının eşzamanlı talepleri tek uç işlemde yürür. Yeni veri yoksa ilk yükleme veya hata durumu gösterilir. Eski veri açıkça işaretlenir ve eski native görev durumu UNKNOWN olarak sunulur. Sağlayıcı çağrılarının mevcut süre sınırları ve hata sonrası beş saniyelik yeniden deneme aralığı korunur.

Web kota ve yerel görev yazımları ile yetkili Codex polling tek mutasyon kilidi kullanır. Durdurma yanıtı, varsa sürmekte olan ölçüm bitip oturum durdurulduktan sonra gönderilir. Sonraki otomatik ölçüm başlamaz. Önizleme herhangi bir sağlayıcı çağrısı yapmaz. Mevcut Host, Origin, CSRF ve loopback denetimleri uygulanmaya devam eder.

## Doğrulama

| Kontrol | Sonuç |
| --- | --- |
| R14 tabanı | 28 manifest dosyası korundu |
| Windows testleri | 95 regresyon ve 9 yeni test, toplam 104 PASS |
| Negatif GPU raporları | Eksik alan, yanlış referans, negatif, NaN, sonsuz ve çelişkili değerler reddedildi |
| HTTP yarış testleri | Tekil sağlayıcı okuması, yavaş okuma sırasında önizleme, yinelenen görev, polling stop ve eski sonuç geçersizleştirme PASS |
| Canlı cmux kabulü | PASS, iki mevcut ajan görüldü |
| Edge masaüstü ve mobil | 1600×900 ve 390×844 kaynak yönetimi ve DeepSeek önizleme PASS. Ajan ve Kaggle geçişleri PASS |
| Bulut yürütme ve otomatik gönderim | Kapalı |

## R15D · Açık kapılar

- **Native telemetri BLOCKED.** Ajanlar canlı, mevcut oturumda gerçek native görev kaydı yok. UNKNOWN korunuyor. Ayrı kabul için benzersiz isimli cmux test oturumu ve terminali açılmalı, kayıtlar yeni terminal kimliğine ve sunucu nesline bağlanmalı. Kurulu hook'lar bu yeni başlangıçta desteklenen yöntemle yüklenmeli. Ücretli veya bulut ajan girdisi yalnız açık onayla kullanılmalı. Native olay ve heartbeat bu terminalde doğrulanmalı. Mevcut ajanlar ve hook ayarları değiştirilmedi.
- **TPU hesaplama BLOCKED.** Mevcut pilot QUEUED. Sekiz hesaplama kontrolünün raporu bekleniyor. Pilot yeniden gönderilmedi.
- **AI-BRAIN BLOCKED.** WORKSPACE_OUT_OF_SCOPE yeniden doğrulandı. Kapsam ve merkezi kayıtlar değişmedi.

