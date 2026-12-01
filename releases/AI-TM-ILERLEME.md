# AI-TM Control Center ilerleme tablosu

**Son kontrol** 2026-12-01

| Alan | Durum | Kanıt veya kalan iş |
| --- | --- | --- |
| R11 yönetim ve cmux veri kabulü | PASS | Kota, sicil, görev defteri ve iki mevcut ajan R13 canlı kabulünde görüldü. |
| R12 Kaggle Compute Center | PASS | Kota, geçmiş, aktif durum ve kapalı gönderim R13 regresyonunda doğrulandı. Üç geçmiş kaydın sağlayıcı durum cevabı 404. |
| R13 Live Agent Manager | PASS | Ayrı ajan ekranı, terminal bağlantısı, geçmiş, UNKNOWN davranışı, masaüstü ve mobil kabul. 89 test geçti. |
| R14A native görev telemetrisi | BLOCKED | Hook tanısı ve taze model alanı eklendi. İki hook kurulu, mevcut oturumda native olay yok. Gerçek görev, model ve heartbeat kabulü açık. |
| DeepSeek GPU çıkarım pilotu | PASS | Mevcut iş COMPLETE. İlk yanıt mevcut. 512 token ve 6,87 token/sn. |
| DeepSeek 4-bit doğrulaması | BLOCKED | NF4 / FP16 rapor beyanı ve 4-bit yükleme ayarı görüldü. Çalışma zamanı katman kanıtı bekleniyor. |
| R14B DeepSeek Inference Center | PASS · yerel önizleme | Serbest prompt, token, temperature, model ve GPU seçimi. Son pilot çıktısı ve iki GPU'nun yerleşim ve bellek verileri görüntüleniyor. |
| DeepSeek serbest prompt yürütme | KAPALI | Kullanıcı girdisi yerel önizlemeye alınır. Gerçek bulut yürütme kapalı. |
| R14 paket ve arayüz kabulü | PASS | Windows 95/95. Edge masaüstü ve mobil önizleme. Mevcut cmux ve Kaggle görünümleri korundu. |
| R15A birleşik kaynak yönetimi | PASS | Yedi kaynak; güncel ve eski kota, ölçüm, reset, yöntem, uygunluk ve geçmiş. Rezervasyon yazımı kapalı. |
| R15B GPU kanıtı | PASS · doğrulayıcı | Eksik rapor reddedilir. Var olan pilot UNVERIFIED_LEGACY. V1 bağlı pilot ve çalışma zamanı 4-bit kanıtı açık. |
| R15C HTTP eşzamanlılığı | PASS | Sağlayıcı okumaları arka planda, kota ve görev yazımları seri. Yinelenen görev ve polling stop testleri geçti. |
| R15 paket ve canlı arayüz kabulü | PASS | Windows 104/104. İki mevcut ajan, masaüstü ve mobil Edge doğrulandı. |
| Kaggle TPU hesaplama pilotu | BLOCKED | Mevcut iş QUEUED. Sekiz kontrolü içeren sonuç raporu bekleniyor. |
| Bulut yürütme ve otomatik gönderim | KAPALI | R12 ve R13 yazma yolları kapalı. |
| R16 Merkezi Task Manager | PASS · yerel ve simülasyon | Kalıcı kuyruk, insan onayı, bağımlılık, atomik yuva, zaman aşımı ve geçmiş doğrulandı. |
| R16 gerçek ajan ve bulut dağıtımı | KAPALI | Yerel sabit test ve simülasyon kullanılır. |
| R17 Intelligent Router | PASS · simülasyon | Kaynak ve ajan kanıtı, karar, SQLite, onay ve simülasyon aynı akışta. 114 Windows testi. |
| R17 canlı maliyet ve ajan seçimi | AÇIK | Fiyat verisi bağlı değil. Native IDLE kanıtı bekleniyor. |
| R17 canlı Kaggle okuması | BLOCKED | Bridge kota ve TPU durumunu döndürmedi. Router kabulü kontrollü GPU kota verisiyle geçti. |
| AI-BRAIN merkezi hafıza | BLOCKED | WORKSPACE_OUT_OF_SCOPE. Proje belgeleri yerelde tutuluyor. |

[R12 kabul kaydı](AI-TM-Control-Center-v0.4.0-r12/R12-KABUL.md) ·
[R13 kabul kaydı](AI-TM-Control-Center-v0.4.0-r13/R13-KABUL.md) ·
[R14 kabul kaydı](AI-TM-Control-Center-v0.4.0-r14/R14-KABUL.md) ·
[R15 kabul kaydı](AI-TM-Control-Center-v0.4.0-r15/R15-KABUL.md)


[R16 kabul kaydı](AI-TM-Control-Center-v0.4.0-r16/R16-KABUL.md)


[R17 kabul kaydı](AI-TM-Control-Center-v0.4.0-r17/R17-KABUL.md)
