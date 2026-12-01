
## 2026-11-29 — Kat 01 şirket işletim planı

İlk teslim, mevcut SOFTWARE örneğinde insan hedefinden ekip planına, doğrulanmış çıktıya ve insan kararına kadar aynı işi ofisten takip etmektir. SaaS arayüzü menü, grafik ve yönetim ekranları için tasarım girdisidir. Tam kapsam MOD-001–MOD-016 ve PH-00–PH-06 üzerinden izlenir.

| Sıra | İş paketi | Kabul ölçütü |
| --- | --- | --- |
| 1 | SOFTWARE akışını ofis girişi, Kernel, çalışma denemesi, çıktı ve rapor boyunca izle. Normal, kısmi delegasyon ve restart durumlarını kaydet. | Hedef, plan, görev ve kanıt sahipleri ile açık bağlantılar kaynak ve test üzerinden belirlenir. |
| 2 | CEO delegasyonunu tek sürümlü Kernel planına bağla. Mevcut görev komutları, bağımlılıklar, claim ve lease kullanılır. | Tekrar istek görev çoğaltmaz. Önkoşulu eksik görev bekler. Başarısız atama görünür. Plan ve görev ilişkileri restart sonrası okunur. |
| 3 | Canlı görünümü proje kapsamlı snapshot ve SSE ile birleştir. Rol, ajan örneği ve çalışma denemesini ayır. | Sahne, liste ve tam ekran aynı işi gösterir. Bağlantı kaybı, lease bitimi ve yetki değişiminde güncellik doğru yansır. |
| 4 | Kat 01'i işletim ekranına dönüştür. Briefing, Orchestrator, Engineer, Research ve QA odalarını gerçek iş bağlamına bağla. | Oda, görev grafiği ve listeden aynı iş açılır. Klavye ve dar ekran üzerinden hedef, engel, teslim ve karar görülebilir. |
| 5 | Karar Kutusu ve CEO raporunu sürümlü çıktıya ve bağımsız doğrulama makbuzuna bağla. | QA, doğrulama ve insan kabulü ayrı okunur. Eski veya eksik kanıtla işlem ilerlemez. Düzeltme geçmişi korunur. |
| 6 | İlk ekibi yerel Kernel, worker, Broker ve bağımsız Verifier ile doğrula. | Normal akış, çift gönderim, claim yarışı, iptal, restart, oturum ayrımı ve tarayıcı davranışı kanıtlanır. İnsan kabulü ayrı kaydedilir. |
| 7 | RESEARCH, SPREADSHEET ve OBLIGATION akışlarını, katalog, hafıza ve bütçe kayıtlarıyla genişlet. | Her iş türünün çıktısı, doğrulaması ve hata davranışı ayrı kabul edilir. Kat genişlemesi somut ekip ve iş ihtiyacına dayanır. |
| 8 | Üretim hazırlığını paralel izle. Ticari kayıt ve self-service SaaS aşamalarını şirket işletimi kanıtına bağla. | Onaylı hedefte kurulum, izolasyon, restore ve yük sınanır. Teklif, müşteri kabulü, fatura ve tahsilat ayrı kayıtlardır. |

### İlk uygulama bulgusu

Yerel ofis submit yolu her çağrıda ayrı Objective, Plan ve Task oluşturuyor. CEO runner alt işleri aynı submit yoluna veriyor, üst görev bağını yerel kayda sonradan ekliyor. Mevcut Kernel görev komutu plan ve bağımlılık kimliği alıyor. Sonraki adım, aynı sürümlü plan altında görev oluşturma ve yürütme için geçerli komut yetkisi, tekrar anahtarı, bağımlılık ve restart readback zincirini doğrulamak.

İlk kod diliminde atanamayan roller ofis durumuna ve arşivlenen koşu verisine eklendi. Kısmi atama bulunan CEO raporu insan incelemesi istiyor. Regresyon senaryosu QA ataması reddedildiğinde tek kabul edilmiş uzman işinin 1/2 olarak raporlanmasını denetliyor.

İkinci kod diliminde kayıtlı Kernel üst görevinin kapsamı ve planı yerel köprüde okunuyor. Alt görev aynı plana yetkili görev komutu üzerinden ve üst görev, aşama, rol bağından türetilen tekrar anahtarıyla ekleniyor. Ofis plan kimliğini makbuzdan gösteriyor.

QA görevi için üretim görevi önkoşulu eklendi. Yerel köprü, önkoşulun aynı projeye ve plana ait olmasını denetleyip Kernel görev komutuna geçiriyor. Ofis runner üretim kabul edilene kadar QA'yı bekletiyor. Delegasyon görünümü önkoşulu gösteriyor. Sentetik adaptör testi bekleme ve kabul sonrası claim davranışını, disk snapshot testi ilişkilerin tekrar okunmasını kapsıyor. Canlı PostgreSQL komutu ve arşivden iş yürütmenin sürdürülmesi açık.

Delegasyon ağacında alt görev, klavyeyle veya tıklamayla açılabiliyor. Seçim görev ayrıntısını açıp odağı özet başlığına taşıyor. Yerel Edge senaryosu sentetik ekip görevinde önkoşul görünümünü ve Enter ile QA ayrıntısına geçişi doğruladı.

Temiz 001–088 PostgreSQL kurulumu için `scripts/verification/office_plan_native_probe.sql` eklendi. Deneme sentetik oturumla gerçek Kernel komutlarını kullanıyor ve aynı plan, bağımlılık, tekrar ve tablodan geri okuma koşullarını sınamayı hedefliyor. İlk koşum `objectives.create` sırasında `permission denied for table operation_permissions` ile durdu. 015'teki proje RLS politikaları bu tabloya başvuruyor. Mevcut değerlendirme kümesinde salt okunur `has_table_privilege` sorgusu, iç komut rolünün tabloyu okuyabildiğini doğruladı. Temiz kurulumla değerlendirme kümesi arasındaki farkın en dar yetkiyle giderilmesi ve plan denemesinin tekrar koşulması açık. Görev ve tekrar kontrollerine henüz ulaşılmadı.

089 adayı iç komut rolünün kayıt defteri okumasını dört sütun ve üç kurucu işlem satırıyla sınırlandırıyor. Devreden çıkarılmış R53 denetleyicisini çağıran eski politikaları kaldırıyor ve R54 korumalarını kullanıyor. Temiz 001–089 geçici PostgreSQL denemesinde üretim ve QA aynı plana yazıldı, bağımlılık tablodan okundu ve aynı QA isteği aynı görev kimliğini döndürdü. Rollback ve kapanış doğrulandı. Ofis köprüsü üzerinden kalıcı kümede uçtan uca yürütme ve yükseltme doğrulaması açık.

088→089 kalıcı yükseltmesi ayrı geçici PostgreSQL kümesinde geçti. Üretim ve QA görevleri ile aynı plan ve bağımlılık kimlikleri commit sonrası ve soğuk restart sonrasında aynı kaldı. Test, uygulamanın kullandığı zorunlu komut makbuzu kapanışını da çalıştırdı. Ofis köprüsünün canlı uçtan uca koşusu açık.

Ofis köprüsü başarılı görev makbuzunu döndürmeden önce PostgreSQL'de aynı tenant ve proje kapsamında hedefi, planı ve bağımlılık listesini geri okuyor. Bu kayıtlar beklenen değerlerle uyuşmazsa yerel yürütmeye geçilmiyor ve başarılı makbuz gösterilmiyor.

Yazım sonrası geri okuma doğrulanamazsa ofis API'si 409 döndürüyor ve form görevin kaydedilmiş olabileceğini bildiriyor. Form yeniden gönderilmeden önce kayıtların kontrol edilmesini istiyor.

WSL zaman aşımı ve Kernel'in belirsiz commit sonucunda ofis aynı 409 akışını kullanıyor. Zaman aşımı regresyonu köprünün yalnız bir kez çağrıldığını denetliyor.

QA incelemesi artık kabul edilmiş üretim çıktısının sınırlı metnini girdi olarak alıyor. QA sonucu, üretim görev kimliğini ve tam çıktının SHA-256 özetini taşıyor. Bu bağ, bağımsız doğrulayıcı makbuzundan ayrı inceleme kaydıdır. Üretim çıktısının QA'ya ulaştığı sentetik runner testinde denetlendi. Disk arşivindeki kesintiye uğramış görevler otomatik yeniden başlatılmıyor.

CEO ekip raporu, ekip kontrolleri geçtiğinde İNSAN KARARI BEKLENİYOR durumunu gösteriyor. Bu yüzey gerçek insan kararını oluşturmuyor. QA görev ayrıntısı üretim çıktısının görev kimliği ve SHA-256 özetini gösteriyor.

İnsan teslim incelemesi için CEO raporuna plan, görev sonuçları, çıktı özetleri ve atanamayan rolleri bağlayan sürümlü karar konusu eklendi. Kanonik JSON özeti değişen teslimi ayırt eder. Kernel verification.accept teknik kabul işlemidir. Gerçek insan kararının bu konuya yetkili ayrı komutla bağlanması açık.

Varsayılan ofis kontrolü çıktı yapısı ve özet tutarlılığını sınar. Ofis bunu yerel çıktı kontrolü olarak gösteriyor. Teslim konusu her görevin kanıt kapsamını içeriyor ve mevcut rapor bağımsız Kernel doğrulamasını UNCONFIRMED olarak işaretliyor. Kernel makbuzunun ofis çıktısına bağlanması insan kararı öncesinde açık.

Ofisteki Ajan Detayı kayıtları ajan örneği kimliğiyle eşliyor. Kabul sekmesi yetkili görev kayıt ekranını açıyor. Ekran teknik kabul için görev, kayıt ve deneme numarasını, varsa beklenen kayıt özetini gönderiyor. Sentetik HTTP tarayıcı testi doğru istek bağını doğruladı.

Kanonik PilotWorkflow, teknik kabulden sonra görev, deneme, kabul kaydı, doğrulama çalışması, kanıt, build ve çıktı head özetini delivery_evidence alanında döndürüyor. Kimliği eksik kabul sonucu doğrulanmış sayılmıyor. Ofis yerel metin çıktısının farklı olduğu durumda bu kanıt başka göreve aktarılamaz. Ofis işini kanonik yürütmeye bağlamak açık.

Ofis runner, kayıtlı SOFTWARE üretim görevini yapılandırılmış kanonik yürütme adaptörüne aktarabiliyor. Dönen makbuzu tenant, proje ve görev üzerinden eşleştirip raporla bağlıyor. Bu adaptör normal CLI başlatmasında yapılandırılmadığından canlı supervisor bağlantısı ve insan kararı hâlâ açık. Sentetik adaptör testi yerel modele geri düşmeden makbuzun görev kartına taşındığını doğruladı.

Ofis köprüsüyle aynı Python geri okuma yordamı 088→089 yükseltmesi sonrasında yeniden başlatılan geçici PostgreSQL kümesinde çalıştırıldı. Görev, hedef, plan ve bağımlılık eşleşti. Yanlış proje kapsamı kayıt döndürmedi. Canlı supervisor dispatch ve insan kararı açık.

Ofis–supervisor adaptörü yürütme isteğini supervisor tarafından sağlanan kayıtlı işten alıyor. PilotWorkflow tenant, proje ve görev bağını dispatch öncesi karşılaştırıyor. Sentetik workflow testinde eşleşen görev bütün teknik akışı tamamladı ve farklı görev süreç başlatılmadan reddedildi. Canlı resolver yapılandırması ve insan kararı açık.

Ofis başlatıcısı aynı süreçteki yetkili supervisor bileşiminin sağladığı görev kayıtlarını tüketebiliyor. Kayıt tenant, proje ve görev anahtarıyla bir kez alınır. Tekrar isteği yeni süreç başlatmaz. Bu aktarım geçici bellektedir ve Kernel kabulü/görev yetkisi oluşturmaz. Canlı supervisor'ın üretim görevi için kaydı oluşturup yayımlaması açık.

Supervisor ile yapılandırılan ofiste üretim işi, aynı tenant/proje/görev için yürütme kaydı yayımlanana kadar kuyrukta bekliyor. Diğer işler kuyruğu kullanabiliyor. Ofis kartı bekleme nedenini gösteriyor. Sentetik test, kayıt yokken işin alınmadığını ve hazır olduğunda çalıştırıldığını doğruladı.

Supervisor, Kernel'de ayrılmış başlatmayı ofise yayımlayabiliyor. Ofis görevi alınana kadar başlatma bileti üretilmiyor. Claim anında mevcut Kernel tüketim komutu ve kapsam kontrolünden sonra kısa ömürlü bilet üretiliyor. Sentetik Kernel sınırı testinde tüketim ve dispatch bir kez çalıştı. Canlı kayıt sağlayıcısının kurulumu ve insan kararı açık.

---

## 2026-11-09 — Kullanıcı düzeltmesi: tam mimari uygulama kapsamı

Canonical workspace: E:\Projeler\Ai_Proje_Ofisi
Tarih: 2026-11-09
Kaynak ajan: Codex
Durum: USER_CONFIRMED_SCOPE; ürün kabulü değildir
Kanıt: Kullanıcının bu sohbetteki açık kapsam düzeltmesi ve hafıza isteği.

Hedef mevcut mimarinin tamamını AiProjeOfisi/ altında uygulamaktır. İlk çalışan akış yalnız ilk entegrasyon/kabul ara teslimidir; tam proje yerine geçmez. Sonrasında mevcut mimaride tanımlı modül ve fazlar uygulanır; kapsam daraltılmaz, kalan mimari sıfırdan tasarlanmaz. Bütün16MOD için uygulanmadı/kaynak hazır/bağlı/gerçek test edildi/kabul edildi durumları görünür tutulur; bütün plan üzerinden ilerleme raporlanır. İlk akış öncesi genişleme kısıtı tam hedefi iptal etmez. Kullanıcı aynı yönü tekrar tekrar açıklamaktan rahatsız; asistan sonraki görevlerde kapsamı kendisi korur ve ana mimari/son eklerle planı kontrol eder. G0/runtime/insan kabulü bu kararla yükselmez.

---

# Uygulama sırası

Durum: 83 SQL kaynak tabanı alındı; clock trigger PUBLIC EXECUTE kaynak düzeltmesi yapıldı; 2 kaynak testi PASS. Gerçek yeni kök DB entegrasyonu NOT_RUN.
Her adımda mevcut tasarım/kod incelenir, eksik davranış testle gösterilir, yalnız ilgili bağlantı uygulanır.

1. MOD-001/002: contracts ve Objective → Plan → Task READY → kalıcı readback. Mevcut GUNCEL constructor ve SQL assembly zincirini incele; gerekli kaynakları izlenebilir şekilde uyarla. Yetkisiz kayıt, rollback, tekrar istek ve yanlış scope testleri.
2. MOD-003: Qualification ve Attempt/claim. Eski lease/fence, çift claim ve Qualification ret testleri.
3. MOD-004/005/006: rootless process launch, engine binding ve Tool Broker. Süre, path, egress, revoke ve crash testleri.
4. MOD-007/008/009: immutable Artifact → bağımsız verifier → Kernel kabul/ret. Doğru patch, yanlış mutant, değiştirilmiş veya boş kanıt testleri.
5. MOD-010/011: authenticated projection ve minimum sonuç ekranı; yeniden giriş/reload, stale cursor ve scope testleri.
6. Aynı akışın tekrarı ve mevcut first13 kabul zincirinin gerçek kanıtla değerlendirilmesi.

Gerçek PostgreSQL/Linux/model koşumundan önce sınırlı ilk TEST ortamı ve insan izni somutlaştırılır. G0 genel kapanışı türetilmez. Statik, fake-driver, fiziksel entegrasyon ve insan kabul sonuçları ayrı tutulur.
MOD-012..015 içindeki ilk akış için zorunlu profil/katalog pinleri, kaynak limitleri, crash/UNKNOWN reconciliation ve güvenli stop/recovery ilgili 1–4. adımlarda uygulanır. Geniş şirket operasyonları ve gelişmiş görseller ilk akıştan sonra ihtiyaçla açılır. MOD-016 kaynak/test/kanıt izlenebilirliği bütün adımlarda uygulanır.

Sıradaki somut engel: 6 finality ve 3 constructor registry tanımının güvenilir policy/bootstrap eşlemesi; synthetic kayıt gerçek onay yerine kullanılamaz. Clock ACL kaynak düzeltmesinin gerçek katalog tekrar doğrulaması da açık.

2026-11-08 devam: Command Host mevcut kaynaktan byte-exact aktarıldı. 11 constructor/finality fake-driver testi ve 2 SQL kaynak testi PASS; eski runtime ağacına import yok. Yeni kökte literal registry kontrolü 9 eksik seed doğruladı. Gerçek izin değerleri tahmin edilmedi; DB commit/readback entegrasyonu hâlâ açık.

Registry readback için registry_preflight.py eklendi: eksik/tekrar satır, boş permission, yanlış scope/class, bozuk revision/digest reddi. 17 kaynak/unit testi PASS. Önkontrol henüz DB hazırlık akışına bağlanmadı; gerçek registry seed ve policy/provenance açık.
Registry reader eklendi: dedicated DB-API bağlantısında read-only repeatable-read snapshot, parametrik sorgu ve bounded timeout; rollback/close. 22 kaynak/unit testi PASS; gerçek DB adapter koşumu NOT_RUN. Mevcut DB kartında gerçek registry/policy ve constructor kabulü açık.

Toplu devam: 23 ek runtime/contracts/native kaynak dosyası, producer/verifier fixture ayrımı ve 3 offline regresyon modülü yeni köke alındı. Son koşum 56 test:54 PASS,2 Linux SKIP,0FAIL. Tam fiziksel zincir ve UI hâlâ açık; evidence/implementation_status.json güncel engelleri gösterir.

Gerçek Linux kontrolü: mevcut kernel-linux314 ortamı Pydantic2.14.0; 56 testin tamamı PASS, SKIP0. Etkileşimli uid0 worker olarak uygun değil. DB için mevcut aipof-dbtest uid999 ve private data/socket0700 doğrulandı; servis aktifliği/uygulama bootstrap kabulü türetilmedi. Windows Pydantic sürüm farkı global kurulum değiştirilmeden bırakıldı; requirements.txt hedefi2.14.0.

9 registry başlangıç tanımı yeni uygulama kararlarıyla 035 içine pasif revision0/digestNULL olarak eklendi. Çelişen mevcut permission/scope/class durumunda abort edilir. GUNCEL baseline değiştirilmedi. Policy onayı/grant ve gerçek SQL execution hâlâ açık. Yeni kaynak koşumu57test55PASS2LinuxSKIP. Tarihsel registry_seed_gap.json aktarım öncesi durumu gösterir.

Gerçek PostgreSQL sınırlı rollback deneyi:83 kaynak compile PASS; synthetic registry injection yok;45registry/9pasif gerekli satır;clock PUBLIC EXECUTE false. Rollback sonrası ayrı connection şema yokluğunu doğruladı;DBstop ve unmount PASS. Yetkili constructor commit/readback ve worker/verifier/UI hâlâ açık. Kanıt evidence/NATIVE_CLOCK_TRIAL_eb21d4ca.json.

Gerçek bootstrap katalog kontrolü: root0/installation_control0/principal0/session0/grant0. İlk güvenilir provisioning/enrollment implementasyonu eksik; yalnız registry eklemek constructor kabulünü açmıyor. Kalıcı iş kaydından önce tasarımdaki r55/r56 root/manifest/consent/proof kayıtlarının güvenli kurulum yolu uygulanmalı. Synthetic doldurma yetkili runtime kanıtı değildir. Kanıt NATIVE_CLOCK_TRIAL_8ecc1ffe.json.
Root enrollment yazıcısına rank0/exact installation scope-lock kontrolü ve ayrı bağlantı read_root eklendi. Revoked/compromised veya alan farkı ret. Windows66test62PASS4LinuxSKIP; gerçek provisioning/identity verifier ve bootstrap arm entegrasyonu henüz NOT_RUN.
Gerçek PostgreSQL root shape deneyi: rank0 installation lock+25alanlı synthetic enrollment insert PASS; duplicate primary key ret PASS. Tam rollback/ayrı connection şema yokluğu/DBstop/unmount doğrulandı. Bu gerçek insan enrollment veya kalıcı provisioning değildir. Kanıt NATIVE_CLOCK_TRIAL_9b119b58.json; native clock UNKNOWN gözlemi trusted clock kabulü değildir.
İç bootstrap kapsamı tarandı:projects.read/projects.create/e0.evaluation_attempt_create eksik3definition035e pasif eklendi;conflict abort. Gerçek83SQLcompile PASS,registry48;rollback/stop/unmount PASS. Windows69test65PASS4SKIP. Kanıt NATIVE_CLOCK_TRIAL_969b10ea.json. Gerçek enrollment/bootstrap ve ana uçtan uca zincir açık.

Uzun entegrasyon dilimi:bootstrap_protocol ve bootstrap_transaction eklendi. R55/R56HMAC native byte match. Sentetik kök/testtransport ile gerçek arm→consume→COMMIT;ayrı connection receipt/objective/plan/consumed/audit/outbox/grant/exactwitness1. HatalıHMACret,replaynonewgrant;cleanup/DBstop/unmount doğrulandı. Son yeniden açılış denemesi clockUNKNOWN nedeniyle root_bounds tarafından reddedildi;bu tekrar edilebilir kabul değil. Linux75PASS0SKIP. Sonraki gerçek eksik postbootstrap session issuer (aktif83SQLde sessions INSERT writer bulunmadı),trustedclock kararlılığı ve gerçek enrollment;ardından Task/worker/verifier/UI. BOOTSTRAP_INTEGRATION_20261108.json önceki hatalı company_commit başlangıç alanını da açıklar.

Session writer eklendi:current r56rootbounds+bootstrapreceipt+humanmembership,orderedauthoritylocks,recheck,hashedtoken,SESSIONepoch0/rank2,audit;no new grants. Gerçek sentetikDB commit/ayrıreadback PASS. İlk komut BLOCKED_TIME_DEPENDENCY ile reddedildi:projectclockepoch/sample enrollment eksik. NativeSYNC preflight bounded20s;source clockguard korunur. Sonuç SESSION_INTEGRATION_20261108.json. Windowssource77test73PASS4LinuxSKIP.


## 2026-11-10 — Tam mimari ilerleme ve bağımsız kontrol

16 modül ve PH-00–PH-06 için takip belgesi: [UYGULAMA_DURUM_MATRISI.md](UYGULAMA_DURUM_MATRISI.md). Antigravity durum/eksik/görev/kanıt alanlarını doldurur; Codex kontrolü ayrı kaydedilir. İlk akış ara kabul hedefidir; kalan fazlar kapsamda kalır. Eski tarihli durumlar güncel doğrulama yerine kullanılmaz.


## 2026-11-10 — Matris bağımsız kontrolü ve sonraki paket

[Codex kontrolü](CODEX_MATRIS_KONTROL_20261110.md): DUZELTME_GEREKLI; 85 PASS/4 SKIP doğrulandı, F01..F08 açık. [Sonraki görev](ANTIGRAVITY_KONTROL_SONRASI_GOREV_20261110.md) tam 16 modül planını, panel görsel incelemesini ve V1/V2 görünür sürüm teslimlerini birlikte kapsar. NOT_DISPATCHED; ürün kabulü değildir.


## 2026-11-11 — Codex ilk kaynak uygulama paketi

[Tarih ve TaskSpec/kanıt raporu](CODEX_UYGULAMA_20261111.md). Mevcut tam16MOD/PH00–06 hedefi korunur. SOURCE_TEST verifier ve runtime girişi ayrıldı; enrolled güven sınırı olmadan runtime DENY, kaynak PASS kabul edilemez. Bounded READY/response/stdout/stderr/exit kontrolleri ve negatifler eklendi. Secret path bypass kaldırıldı, consent yardımcı APIsi mevcut binding kontrollerine bağlandı. E2E preflight 43 çağrıda17uyuşmazlık buldu; wrapper ortam kurmadan exit2 ile duruyor. Bu erken ret, E2E wiring tamamlandı demek değildir.

Kanıt EV-CODEX-20261111-UNIT:104PASS4SKIP105subtest, Windows SOURCE_TEST/UNIT/FAKE_DRIVER. GUNCEL/DOGRULA exit1 CALISMA_DURUMU.md hash uyuşmazlığı sürer. Önceki P0-1/P0-2 TAMAMLANDI etiketleri bu tarihte KISMEN/ACIK olarak değerlendirilir. Gerçek OS isolation/enrolled receipt validator ve PilotSession owning API bağları sıradaki kaynak işleridir. PH05/06 kapsamda; G0OPEN,first130/13,runtimeNOT_RUN. Detay, allowlist/base hash/negatif/rollback ve komut logları raporda.


## 2026-11-11 — İkinci uygulama dilimi: kanonik pilot bağlantısı

[TaskSpec/kanıt raporu](CODEX_PILOT_BAGLANTISI_20261111_02.md), TASK-CODEX-20261111-04. Mevcut PilotSession; exact worker/controller/task/attempt/fence, signer ve watchdog bağlarıyla ProducerOutputAdapter→Broker→Kernel/effect→patch receipt→current reply guard→stop/cleanup akışına bağlandı. Launcher observation parent pipe devri için from_launch_observation eklendi; metadata kontrolü exec/enrollment kanıtı değildir. Commit-confirmed patch receipt üst katmana taşınır; verification NOT_RUN, quiescence NOT_OBSERVED.

Final kaynak koşumu121PASS4SKIP112subtest; DB/OS doubles kullanıldı. Eski E2E betiği önkontrolünde17uyuşmazlık sürer; yeni kaynak bağlantısı bunları kapatmış sayılmaz. Sonraki kaynak işi custom trial wiringini canonical PilotSession ve exact Kernel command/result sözleşmelerine uyarlamaktır. MOD008 actual isolation/receipt validator, MOD010/011 UI/reload, PH05/06 tam kapsamda açık. G0OPEN,first130/13,runtimeNOT_RUN. A DOGRULA bu dilimde tekrar koşulmadı; önceki hash hatası açık.


## 2026-11-12 — Güven girdisi alt dilimi

[Kaynak/test raporu](CODEX_GUVEN_GIRDILERI_20261112.md):125PASS4SKIP; E2E preflight15uyuşmazlık(önce17),42doğrudan çağrı/1dinamik atlama. Supervisor consent pin/root ve enrolled secret fd bağlantısı uygulandı; gerçek entegrasyon/tam modül kabulü yok. GUNCEL doğrulaması CALISMA_DURUMU.md hash hatasında; G0OPEN,first13 0/13.


## 2026-11-12 — Kanonik workflow bağlantısı

[Kaynak/fake-driver raporu](CODEX_KANONIK_AKIS_20261112.md):144PASS4SKIP. Launch callback/engine bind → PilotSession/Broker/patch → bağımsız stop reconciliation → verifier/pipeline bağlandı. Eski sentetik E2E ve wrapper byte-exact yedekte; aktif giriş supervisor portları ister. Yeni preflight5kontrol/2dinamik atlama/29introspect edilemeyen çağrı/0finding; eski15uyuşmazlıkla aynı payda değildir. runtime_ready=false; CLIexit2. Gerçek enrolled Linux/DB/verifier kabulü açık; G0OPEN,first13 0/13; tam modül kapanışı yok.


## 2026-11-12 — Linux parent descriptor doğrulaması

[Supervisor kaynak/ortam raporu](CODEX_LINUX_SUPERVISOR_20261112.md):handoff constructor hatasında double-close/fd reuse riski düzeltildi; somut Linux LaunchObservationCloser kanonik workflowa bağlandı. Windows149PASS9SKIP; Linuxuid999 158PASS0SKIP. Gerçek parent pipe/pidfd testleri worker/verifier izolasyon kabulü değildir. Runtime profileJSON yok; clock/observer/verifier/enrollment ve namespace/cgroup kabulü açık. G0OPEN,first13 0/13,tam modül kapanışı yok.


## 2026-11-12 — Observer ölçüm ve pinli alt profil

[Kaynak/sensör raporu](CODEX_OBSERVER_OLCUM_20261112.md):pinli bounded ölçüm alt profili; Linux proc/pidfd/cgroup reader; launch/stop observer ve enrollment recheck validatorları; workflow bind/close bağlantısı eklendi. Windows162PASS11SKIP; Linuxuid999 173PASS0SKIP. Sensör probe ve fake-driver zinciri gerçek worker/verifier qualificationı değildir. Ayrı OS IPC/enrollment/authority readback/runtime verifier ve tam runtime profili açık. G0OPEN,first13 0/13; tam16MOD/PH00–06 kapsamı ve açık kabul sınırları korunur.


## 2026-11-12 — Servis/IPC ve verifier kaynak teslimi

[Kaynak ve gerçek kabul engelleri](CODEX_SERVIS_VERIFIER_20261112.md):bounded peer-credential/SCM_RIGHTS RPC, sabit servis handlerları/istemcileri,13case evaluator, private append-only receipt readback ve service_workflow bağlantısı uygulandı. Windows174PASS20SKIP; Linuxuid999 194PASS0SKIP. AyrıUID999/65534 gerçek IPC probePASS yalnız mekanizma kanıtıdır; enrollment değil. Gerçek profile/enrollment/Kernel readback/qualified candidate launcher bağları açık; ACTUAL_INTEGRATION_BLOCKED. İlk13gerçek kabul TAMAMLANAMADI; G0OPEN,first13 0/13,tam modül kapanışı yok. Tam16MOD/PH00–06 hedefi korunur.


## 2026-11-13 — Başlangıç receipt ve yetki adapterleri

[Kaynak/fake-driver raporu](CODEX_YETKI_ADAPTERLERI_20261113.md):DBsiz grant/revoke başarı stubı kaldırıldı; genel issuer açıkça BLOCKED, revoke mevcut CAP-017 Kernel rotasına bağlandı. Dedicated readonly BootstrapReadback ve entry tenant/project/generation/witness kontrolü eklendi. Windows187PASS20SKIP;Linuxuid999 207PASS0SKIP. Gerçek DB/SELECT yetkisi/enrollment/profile/launcher bağları ve native kabul açık; P0-1/P0-3 yalnız kısmi ilerledi. G0OPEN,first13 0/13,tam16MOD/PH00–06 kapsamı korunur.


## 2026-11-13 — PostgreSQL okuyucu mekanizma kanıtı

[Geçici DB raporu](CODEX_POSTGRES_READER_20261113.md):uid999/PostgreSQL18.6 yeni private temp kümede bootstrap reader pozitif/12negatif PASS;actual readonly/repeatable-read ve restart sonrası readback doğrulandı. Stop/küme silme PASS; mevcut DB ve83guarded kaynak kullanılmadı. Minimal SQL fixture/sentetik roller gerçek RLS/enrollment/uygulama kabulü değildir. Ürün kodu değişmedi; önceki22pin aynı;207suite yeniden koşulmadı. Gerçek approved katalog/reader/enrollment/profile ve first13açık;G0OPEN,first13 0/13,tam modül kapanışı yok.


## 2026-11-13 — Native bootstrap readback ACL

[Dar native okuma ve deney raporu](CODEX_NATIVE_READBACK_ACL_20261113.md): SQL084 ve NativeBootstrapReadback eklendi; caller tablo yetkisi almıyor. 84 kaynaklı boş native katalog derleme/ACL PASS; FORCE RLS minimal pozitif witness ve12negatif/restart PASS. Windows192PASS20SKIP;Linux212PASS0SKIP. Gerçek native bootstrap/enrollment/launcher/verifier kabulü açık; G0OPEN,first13 0/13;tam16MOD/PH00–06 kapsamı korunur.


## 2026-11-13 — Root okuyucusu native sürücü düzeltmesi

[Önce/sonra kanıtı ve başlangıç bağımlılıkları](CODEX_ROOT_READER_20261113.md): read_root doğru native UUID kaydını string eşitsizliğinden reddediyordu; SQL text sınırı ve immutable beklenen kayıt snapshotı eklendi. Tam native katalogda sentetik admin insert/commit ve ayrı readback PASS; revoked/compromised/wrong digest ret. Gerçek kimlik/consent/custody/provisioning ACL kanıtı değildir. Linux214PASS0SKIP;Windows194PASS20SKIP;preflight24call0finding. G0OPEN,first13 0/13;tam16MOD/PH00–06 kapsamı korunur.


## 2026-11-13 — Başlangıç izninin güncelliği

[Kontrol bağlantısı ve sınırları](CODEX_CURRENT_WINDOW_20261113.md): SQL085 ve bootstrap_window.py mevcut r56 root/clock kontrolünü dar provisioning API üzerinden erişilebilir yapar. Native missing enrollment/wrong user/internal execute ret ve ACL PASS;gerçek pozitif current root/time kabulü açık. Bu genel runtime/observer yetkisi değildir. Linux221PASS0SKIP;Windows201PASS20SKIP;85kaynak inert assembly. G0OPEN,first13 0/13;tam16MOD/PH00–06 korunur.


## 2026-11-14 — Açılabilir görev ekranı

[Görev ekranı ve gerçek bağlantı sınırı](CODEX_GOREV_EKRANI_20261114.md):127.0.0.1:8766 local UI,iş isteği/kayıt sorgusu,existing Kernel execute/emission adapterı ve ofis gezinmesi hazır. Default gerçek backend bağlı değil;gönderim kapalı. Desktop/mobile browser PASS;mock gönderim/readback native kabul değildir. Windows211PASS20SKIP;Linux231PASS0SKIP. Gerçek DB/session/worker/verifier ve ilk teslim açık;G0OPEN,first13 0/13;tam16MOD/PH00–06 korunur.


## 2026-11-14 — Ayrı veritabanı temeli çalışıyor

[Yerel PostgreSQL](CODEX_YEREL_POSTGRES_20261114.md) kuruldu;emptyDB/restart/peer/TCPkapalı doğrulandı. Uygulama şeması/ayrı leastprivilege bağlantı ve başlangıç authority/oturum sonraki iş;SQLguardlar değiştirilmedi. Gerçek Objective/agent/verifier teslimi açık;G0OPEN,first13 0/13;tam16MOD kapsamı korunur.
