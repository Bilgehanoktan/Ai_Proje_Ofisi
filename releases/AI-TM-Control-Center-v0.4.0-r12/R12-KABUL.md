# AI-TM Control Center R12 kabul kaydı

**Tarih** 2026-12-01  
**Kaynak** Codex, Windows üzerinde kurulu Compute Bridge ve canlı Kaggle okumaları.

## Değişiklikler

- Ayrı Kaggle ekranı GPU ve TPU kalan/toplam kotasını, ölçüm zamanını ve sağlayıcının kota yenileme zamanını gösterir.
- Son Kaggle çalıştırmaları geçmiş tablosuna alınır. Mevcut pilot ve en fazla sekiz ek kayıt için güncel çalışma durumu sorgulanır. Kuyrukta veya çalışıyor olarak doğrulanan görevler aktif tabloda görünür.
- Son pilotun çıktı özeti sağlayıcının tamamlanma durumu ve sekiz başarılı TPU hesabı içeren raporla açılır. Diğer görevlerin sonuç bölümü Kaggle üzerindeki çıktı sayfasına bağlanır.
- GPU/TPU kaynak seçimi açık, gönder düğmesi kapalı. HTTP gönderim yolları mevcut Host ve Origin korumaları altında 403 döndürür. Bridge çağrı listesi okuma işlemleriyle sınırlıdır.
- Katmanlar `kaggle_center.py`, `bridge-read.ps1` ve mevcut `control_center.py` yönlendiricisidir. Kurulu Bridge’in `quota`, `list`, `status`, `output` komutları ve aynı kurulumun Kaggle CLI durum komutu kullanılır.

## Doğrulama

| Kontrol | Sonuç |
| --- | --- |
| R11 kaynak manifesti | 17 dosyanın SHA-256 değeri eşleşti |
| Windows birim testleri | 76 R11 ve 6 R12 testi geçti |
| Canlı R12 veri kabulü | cmux sunucusu önce/sonra, kota, ajan kayıtları ve görev defteri geçti. İki beklenen ajan görüldü |
| Edge 1600×900 ve 390×844 | Gerçek kota değerleri, taşmasız yerleşim, TPU seçimi, kapalı gönderim ve ajan izleme bağlantısı doğrulandı |
| Canlı kota | Son tarayıcı ölçümünde GPU 29.96 / 30.00 saat ve TPU 20.00 / 20.00 saat |
| Canlı görevler | Beş kayıt. Bir `RUNNING`, mevcut TPU pilotu `QUEUED`, üç durum sorgusunda Kaggle HTTP 404 |
| Pilot çıktısı | Bridge `output` çağrısı döndü. TPU hesaplama raporu çıkmadı |
| Bulut yürütme ve otomatik görev gönderimi | Kapalı. Pilot yeniden gönderilmedi |

İlk sandbox test turunda localhost izin hatasıyla üç test çalıştırılamadı. İzinli
Windows test turunda tam regresyon ve R12 testleri geçti. İlk tarayıcı kontrolü
GPU kotasını sabit bir değere bağladığı için kullanım değişince durdu. Son
kontrol canlı kota biçimini ve ekrandaki davranışı doğruladı.

## Açık konular

- **TPU hesaplama kabulü açık.** Mevcut pilot tamamlandığında Bridge çıktısından TPU backend, sekiz cihaz ve sekiz başarılı hesaplama kontrolü görülmeli.
- Üç geçmiş kaydın sağlayıcıdaki durum uç noktası 404 döndü. Panel bu kayıtların çalışma durumunu bilinmiyor gösterir. Pilot dışı çıktı bağlantıları tarayıcı kabulünde açılmadı.
- Kaggle okuması zaman aşımına uğrarsa görünüm hata kodu gösterir. R11’in tek iş parçacıklı HTTP sunucusu, okuma sürerken diğer istekleri bekletebilir.
- **AI-BRAIN hafıza kapısı BLOCKED.** Koruma kodu ve etkin yetkili yapılandırma salt okunur incelendi. R11 çalışma alanı `Projects` içinde birebir eşleşmedi. Çalışma alanını içeren bir `DiscoveryRoots` girdisi de bulunmadı. Bu nedenle kapı `WORKSPACE_OUT_OF_SCOPE` döndü. İzin yapılandırması ve AI-BRAIN kayıtları değişmedi.
