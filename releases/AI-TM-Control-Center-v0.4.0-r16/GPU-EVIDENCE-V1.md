# GPU kanıt sözleşmesi V1

Çıktı, işin kendi rapor JSON nesnesidir. Doğrulayıcı raporu yalnız tamamlanmış Bridge işi için değerlendirir. Çıktı okumasından önce ve sonra Bridge aynı Kaggle referansını ve aynı tamamlanma durumunu döndürmelidir. Orijinal pilot çıktıları korunur.

| Alan | Koşul |
| --- | --- |
| schema_version | Tam sayı 1 |
| kaggle_ref | Bridge durumundan gelen sahip/görev referansıyla tam eşleşen değer |
| model | Çalıştırılan tam model kimliği. R15 kataloğunda deepseek-ai/DeepSeek-R1-Distill-Qwen-14B |
| status | PASS |
| answer | Boşluk dışında en az bir karakter |
| generated_tokens | Pozitif tam sayı |
| generation_seconds | Pozitif sonlu sayı |
| gpu_count | 1–8 arası tam sayı |
| device_map | Bileşen adlarını aygıta bağlayan nesne. En az bir geçerli GPU yerleşimi |
| load_seconds / effective_tokens_per_second | İsteğe bağlı. Sonlu değer. Bildirilen hız, token ve süreyle %2 tolerans içinde uyuşmalı |
| gpu_memory_gib / peak_allocated_gib | İsteğe bağlı. GPU sırasına göre vektörler. Tepe tahsis kapasiteyi aşamaz |
| gpu_utilization_percent | İsteğe bağlı. GPU başına doğrudan ölçüm. Her değer 0–100 |
| is_loaded_in_4bit / linear4bit_modules | İsteğe bağlı. Çalışma anındaki model özelliği ve gerçek Linear4bit modülleri sayısı. İkisi de pozitif kanıt olmadan 4-bit kabulü verilmez |

V1 ile işe bağlanan ve zorunlu alanları doğrulanan rapor VERIFIED gösterilir. Eski rapor zorunlu çıkarım alanlarını karşılasa bile referans ve sürüm taşımıyorsa UNVERIFIED_LEGACY gösterilir. Eksik ve çelişkili rapor reddedilir. Aygıt yerleşimi, tepe bellek tahsisi ve işlem yoğunluğu ayrı kanıtlardır. Normalleştirici bir yoğunluk sayısı türetmez. R15 kaynaklarından yeni bulut işi oluşturulmaz.

