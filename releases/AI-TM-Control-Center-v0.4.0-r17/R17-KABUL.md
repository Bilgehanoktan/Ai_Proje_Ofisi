# AI-TM Control Center R17 kabul kaydı

**Tarih** 2026-12-01  
**Kaynak** Codex, Windows/WSL, kurulu cmux ve Kaggle Bridge.

## Bütünleşik görev akışı

R16 görev ekranına eklenen Intelligent Router, görev türünü R15 kaynak kataloğuyla eşleştirir. Codex ve Antigravity adaylarında güncel kota, kaynak politikası, bağlı terminal ve taze native IDLE kaydı gerekir. Kaggle adaylarında ilgili hızlandırıcı türü, sağlayıcı bağlantısı ve güncel kullanılabilir kota gerekir. Yerel doğrulama hedefi R16'nın sabit SHA-256 işlemini kullanır.

Uygun adaylar mevcut maliyet, süre, kota ve kararlı hedef sırasıyla değerlendirilir. Ölçülmüş süre sınırı aşılırsa aday elenir. Maliyet veya süre için güvenilir veri yoksa alan bilinmiyor görünür. R15'in doğrulanmış GPU raporu elde edilirse yükleme ve üretim süresi önceki benchmark referansı olarak alınabilir. Var olan UNVERIFIED_LEGACY pilotundan süre tahmini üretilmez. R17 için canlı fiyat sağlayıcısı bağlı değildir. Maliyet ve süre tercihi kontrollü verilerle test edilir.

Karar, aday gerekçeleri, kaynak ölçüm zamanı ve model bilgi kaynağı görevle aynı SQLite işleminde saklanır. Karar bir anlık görüntüdür. Seçilen görev insan onayı bekler. Manuel yürütme, mevcut R16 yuva rezervasyonunu ve görev/sonuç defterini kullanır. Bulut ve ajan hedefleri simülasyonla sonuçlanır. Canlı sağlayıcı kotası tüketilmez. R16'nın elle hedef seçme yolu mevcut.

## Doğrulama

| Kontrol | Sonuç |
| --- | --- |
| R16 kaynak bütünlüğü | 38 manifest dosyası eşleşti |
| Windows testleri | 109 regresyon ve 5 yeni Router testi, toplam 114 PASS |
| Canlı cmux | Veri kabulü PASS ve iki mevcut ajan |
| Edge 1600×900 | Kontrollü Kaggle GPU kota verisi → router → SQLite görev → insan onayı → SIMULATED |
| Edge 390×844 | Yerel router → SQLite görev → insan onayı → SUCCEEDED |
| Güvenlik | Cloud execution ve automatic dispatch kapalı. Gönderim rotası 403 |

## Açık kabul kapıları

- Codex ve Antigravity için gerçek native IDLE kanıtı ve gerçek dağıtım kabulü açık. Router güvenilir gözlem yoksa ajanı seçmez.
- GPU V1 görev referansı ve 4-bit çalışma kanıtı açık. Ollama, genel yerel çıkarım ve dinamik fiyat verisi R17 kapsamında devreye alınmadı.
- Mevcut TPU pilotu yeniden gönderilmedi. Son doğrulanmış durum QUEUED. R17 canlı GPU kotası ve TPU durum okuması BRIDGE_READ_FAILED nedeniyle BLOCKED. Ham çıktı kaydedilmeden hata sınıfı kontrol edildi. Kota çağrısı kimlik doğrulama, durum çağrısı erişim reddi bildirdi. Sekiz hesaplama kontrolü R17'de doğrulanamadı.
- AI-BRAIN WORKSPACE_OUT_OF_SCOPE nedeniyle BLOCKED. İzin kapsamı ve merkezi kayıtlar değiştirilmedi.

12 eşit ağırlıklı aşamanın 6'sı R17 simülasyon kabulüyle kapalıdır. İki kısmi aşamaya yarım ağırlık verilirse 7/12 olur. Bu hesap iş yükünü ölçmez.

