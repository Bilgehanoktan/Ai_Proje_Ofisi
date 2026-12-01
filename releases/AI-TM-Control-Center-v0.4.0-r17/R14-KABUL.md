# AI-TM Control Center R14 kabul kaydı

**Tarih** 2026-12-01  
**Kaynak** Codex, Windows/WSL, kurulu cmux ve Compute Bridge.

## R14A · Native ajan telemetrisi

- Canlı cmux veri kabulü PASS ve iki mevcut ajan bağlı.
- Codex ile Antigravity hook kurulumu cmux tarafından installed bildirildi. İki çalışan terminalin kimliği mevcut sicille eşleşti. Bu oturumda `agent list` boş döndü. Kurulum, çalışan süreçte hook etkinleşmesini ve olay teslimini kanıtlamıyor. Kurulu CLI, hook'ların sağlayıcı süreç başlarken yüklendiğini ve cmux soketi ile hook ortamının devralınmasını beklediğini bildiriyor. Kesin kök neden doğrulanmadı.
- Panel kurulum durumunu ve native kayıt yokluğunu gösterir. Taze, terminalle eşleşen hook kaydındaki desteklenen model kimliği gösterilebilir. İki canlı ajanın görev durumu UNKNOWN. Canlı model, native heartbeat ve uçtan uca gerçek olay teslimi BLOCKED.
- Mevcut ajanlar kapatılmadı ve yeniden başlatılmadı. Hook ayarları değiştirilmedi, test olayı enjekte edilmedi, ajanlara görev gönderilmedi. Kontrollü testler güvenilir ve güvenilmez native model alanlarının ayrımını doğruladı.

## R14B · DeepSeek Inference Center

- Kurulu `cmux-gpu` Bridge üzerinden tamamlanmış pilot ve yanıtı görüntülenir. Görünüm Bridge'in son GPU pilotu ile sınırlı. Mevcut model ve GPU profili seçilebilir. Önizleme prompt, temperature ve token sınırını doğrular. Pilot hızına göre üretim süresini tahmin eder. Tahmin model yükleme ve kuyruk süresini kapsamaz.
- Önizleme POST isteği Host, Origin ve CSRF doğrulaması ister. Girilen prompt yalnız yerel HTML'de kaçışlanarak gösterilir. Önizleme Bridge'i çağırmaz veya bir gönderim kaydı oluşturmaz. Onay, görev önizlemesine aittir. Cloud execution ve automatic dispatch kapalı. Gönderim URL'si 403 döndürür.
- Canlı pilot COMPLETE ve rapor PASS. 512 token, 6,87 token/sn, yükleme 271,64 sn, çıkarım 74,54 sn. Rapor iki GPU'ya 15 ve 37 model yerleşim girdisi ile sırasıyla 4,31 ve 6,63 GiB tepe tahsis gösterdi. Bunlar yerleşim ve bellek kanıtı. GPU başına işlem yoğunluğu ölçülmedi.
- Raporda NF4 / FP16 beyanı ve pilot kaynağında `load_in_4bit=True` görüldü. Çalışma anında `is_loaded_in_4bit` ve 4-bit katman sayısı raporlanmadığından doğrudan 4-bit çalışma kabulü BLOCKED. Eldeki pilot tekrar gönderilmedi.

## Kabul ve açık işler

| Kontrol | Durum |
| --- | --- |
| R13 temel paket kaynak bütünlüğü | 25 dosya eşleşti. Önceki sürüm kaynağı korundu |
| Windows birim testleri | 89 mevcut ve 6 yeni, toplam 95 PASS |
| Edge | 1600×900 ve 390×844 DeepSeek görünümü ve onaylı yerel önizleme PASS. Ajan ve Kaggle gezinmesi ve gönderim kilitleri PASS |
| Canlı cmux ve mevcut kota işlevleri | Canlı cmux veri kabulü PASS. Codex süreli kota akışı regresyonda PASS. Antigravity manuel akışı korundu |
| TPU pilotu | QUEUED. Gerçek sekiz kontrol BLOCKED. Yeniden gönderim yapılmadı |
| AI-BRAIN | WORKSPACE_OUT_OF_SCOPE tekrar doğrulandı. Yetki ve hafıza yazımı kapalı |
| Sunucu performansı | GPU ekranındaki canlı Bridge okuması 6,83 sn ölçüldü. Tek iş parçacıklı HTTP sunucusunda diğer istekler bu süre boyunca bekleyebilir. Üretim yük testi ve sunucu mimarisi değişikliği açık |

