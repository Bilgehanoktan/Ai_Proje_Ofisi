# AI-TM Control Center R13 kabul kaydı

**Tarih** 2026-12-01  
**Kaynak** Codex, kurulu Windows/WSL çalışma zamanı ve sağlayıcı çıktı raporları.

## Değişiklik ve sınırlar

- `agent_manager.py` mevcut cmux sunucu nesli ve ajan sicilini kullanır. Terminal bağlantısı, son doğrulanmış terminal okuması, native heartbeat ve görev durumu ayrı alanlardır. Terminal revizyonu değiştiğinde panel bu değişimin gözlem zamanını gösterir.
- Native bağ için doğrulanmış terminal ve aynı sunucu nesli gerekir. Belirsiz, yinelenmiş, gelecekte tarihli veya 120 saniyeden eski native sinyal görev durumunu kanıtlamaz. Genel cmux `blocked` ve `done` sinyalleri onay, girdi veya başarı türünü ayırt etmeye yetmez.
- IDLE, RUNNING, WAITING_APPROVAL, WAITING_INPUT, COMPLETED, FAILED, OFFLINE ve UNKNOWN uygulama durumları desteklenir. Kesin bekleme ve sonuç durumları açık tipli veriyle, aktif görev ilişkisi güvenilir görev kimliğiyle doldurulur. Terminal kapanışı ajan görünümünde OFFLINE gösterebilir. Görev sonucu bu durumda UNKNOWN kalır.
- Olay tablosu mevcut sicil kayıtları ve panel sürecinde son gözlenen geçişleri birleştirir. Yenileme sicile yazmaz. Panel gözlemleri sunucu yeniden başladığında sıfırlanır.
- Agent Manager 15 saniyede bir yenilenir. Kaggle ekranı, R12 geçmişi ve mevcut yönetim işlevleri korunur. Agent Manager için gönderim veya oturum yönetimi yazma rotası yoktur.

## Doğrulama

| Kontrol | Sonuç |
| --- | --- |
| R12 kaynak manifesti | 22 dosya SHA-256 eşleşti |
| Windows testleri | 82 R12 ve 7 R13 testi geçti |
| Canlı cmux veri kabulü | Sunucu önce/sonra, kota, sicil ve görev defteri PASS |
| Canlı ajanlar | Codex ve Antigravity terminali CONNECTED. İkisinin native görev durumu UNKNOWN |
| Native kaynak incelemesi | Kurulu cmux, Codex ve Antigravity hook durumunu installed bildirdi. `agent list` sıfır native kayıt döndürdü |
| Edge masaüstü ve mobil | 1600×900 ve 390×844 boyutlarında iki ajan, UNKNOWN davranışı, responsive Agent Manager ve Kaggle ekran geçişi PASS |
| Kaggle regresyonu | Kota kartları, kapalı gönderim ve 404 kayıtlarının açık hata gösterimi PASS |
| Bulut yürütme ve otomatik gönderim | Kapalı. Ajan oturumları ve kurulu hook’lar değiştirilmedi |

## GPU ve TPU pilotları

Mevcut DeepSeek R1 Distill 14B GPU işi `cmux-gpu status` ile COMPLETE,
`cmux-gpu output` raporuyla PASS doğrulandı. İki GPU raportlandı. Model
yükleme 271,64 sn sürdü. İlk yanıt raporda mevcut. 512 token 74,54 sn’de
üretildi. Raporun efektif hızı 6,87 token/sn. Yanıt içeriği bu kayda alınmadı.

Mevcut Kaggle TPU pilotu QUEUED. Çıktı çağrısı döndü ve TPU raporu bulunmadı.
İki pilot da R13 kapsamında yeniden gönderilmedi.

## BLOCKED ve kalan kabul

- **Native canlı görev ayrıntıları BLOCKED.** Kurulu hook’lar bu oturum için native kayıt vermedi. Ayrıntılı görev durumları, aktif iş ilişkilendirmesi, canlı model ve native heartbeat için gerçek veri kabulü açık. Sınıflandırma ve güvenli fallback testleri kontrollü kayıtlarla çalıştı.
- **4-bit çalışma kanıtı BLOCKED.** GPU raporu yükleme ve çıkarımı doğruluyor. Çalışma anındaki 4-bit kuantizasyonu ayrı bir alanla doğrulamıyor.
- **TPU hesaplama kabulü BLOCKED.** Kuyruk tamamlandığında sekiz gerçek hesaplama kontrolüne ait sonuç bekleniyor.
- **AI-BRAIN BLOCKED.** Devralınan `WORKSPACE_OUT_OF_SCOPE` kaydına göre kanonik çalışma alanı Projects ve DiscoveryRoots tarafından kapsanmıyor. Yetkiler değiştirilmedi ve merkezi hafıza yazımı yapılmadı. [Salt okunur kapsam incelemesi](R12-KABUL.md).
- Serbest prompt arayüzü açık geliştirme kalemi. R13 canlı izleme kapsamı ve gönderim kilidi korunuyor.
