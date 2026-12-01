# AI-TM Control Center R16 kabul kaydı

**Tarih** 2026-12-01  
**Kaynak** Codex, Windows / WSL ve Edge.

## Merkezi görev kuyruğu

- Görevler, bağımlılıklar, deneme sayısı, sonuç ve olay geçmişi ayrı SQLite defterinde tutulur. İlk kayıt açık kullanıcı işlemiyle oluşturulur.
- Görev önce insan onayı bekler. Yürütme ayrıca manuel başlatılır. Sıradaki uygun görev öncelik, ardından oluşturma sırasına göre seçilir. Bir görev daha önce oluşturulmuş bir göreve bağlanabilir, böylece iç içe bağımlılık desteklenir ve döngü oluşmaz.
- Yerel doğrulayıcı yalnız sabit test verisinin SHA-256 değerini hesaplar. Codex, Antigravity ve Kaggle hedefleri gerçek ajan çalıştırması yerine simülasyon sonucu üretir. Hedef eşlemesi statiktir. Canlı görev dağıtımı ve model seçimi sonraki aşamalardır.
- Rezervasyon ile görev sahiplenme tek SQLite işleminde yapılır. Bir yerel ve bir simülasyon yuvası bulunur. Bunlar canlı sağlayıcı kotası tüketmez. Sahiplenme kimliği geç ya da iptal edilmiş yürütmenin sonradan sonuç yazmasını engeller.
- Zaman aşımı, görevin sahiplenme süresine göre belirlenir. Süresi geçmiş görev ekranda TIMED_OUT görünür. Sonraki mutasyon bu durumu deftere yazar ve rezervasyonu serbest bırakır. Hata veya zaman aşımından sonra yeniden deneme en fazla üç toplam girişim ve yeni insan onayı gerektirir. Otomatik yeniden yürütme yoktur.
- R15 Host, Origin, CSRF, loopback ve gövde sınırları korunur. Tekrar gönderilen aynı oluşturma kimliği ikinci görev üretmez. Görev adı kabuğa veya sağlayıcıya iletilmez.

## Doğrulama

| Kontrol | Sonuç |
| --- | --- |
| R15 kaynak bütünlüğü | 34 manifest dosyası eşleşti |
| Windows birim testleri | 104 regresyon ve 5 yeni SQLite/HTTP testi |
| Edge | 1600×900 yerel görev ve 390×844 bulut simülasyonu akışı |
| Canlı cmux | Mevcut iki ajan ve veri kabulü |
| Cloud execution / automatic dispatch | Kapalı |

## Açık kabul kapıları

Canlı native telemetri, V1 GPU çalışma kanıtı, TPU hesaplama, kalıcı Kaggle kota geçmişi ve AI-BRAIN yetkilendirmesi R16 kapsamı dışında açık kalır. AI-BRAIN kapısı WORKSPACE_OUT_OF_SCOPE durumundadır. Yetki ve merkezi kayıt değiştirilmedi. Canlı kota rezervasyonu ve gerçek ajan çalıştırma bu sürümde yapılmaz.

