# vps-tunnel

[English](README.md)

Cihazlarının internetini kendi sunucundan geçirir ve sunucundaki özel servislere ulaşmanı sağlar. Sunucuda
dışarıya port açman gerekmez. Kurulumu bir yapay zekâ agent'ı yapsın diye hazırlandı: agent'ına bu repoyu
ver, [AGENTS.md](AGENTS.md) dosyasını izlesin.

```
uygulamaların → sing-box → Cloudflare tüneli → cloudflared → Xray → internet
                (cihazın)                      (sunucun)          ↘ özel servislerin
```

## Kurulum
SSH ile bağlanabildiğin, systemd kullanan bir Linux sunucun olmalı. Agent'ına şunu yaz:

> https://github.com/ekrem4rda/vps-tunnel sistemini benim sunucumla kur. SSH adresi: `sunucum`.

Kendin kurmak istersen:

```sh
scp server/setup.py sunucum:/tmp/vps-tunnel-setup.py
ssh sunucum 'sudo python3 /tmp/vps-tunnel-setup.py install'
python3 client/client.py fetch --ssh sunucum     # cihazında sing-box 1.14+ olmalı
python3 client/client.py test
python3 client/client.py proxy                   # 127.0.0.1:1080 adresinde proxy açar
```

Windows'ta `python3` yerine `python` yaz.

Yerel proxy her işletim sisteminde aynı şekilde çalışacak biçimde yazıldı. Bütün sistemi tünelden geçirmek için
macOS'ta [örnek betikler](reference/macos) var. Linux ve Windows için bu kısmı agent'ın yazar.

## Okul ağında kullanım
Bazı okul ve iş yeri ağları, HTTPS trafiğini çözebilmek için kendi kök sertifikalarını yüklemeni ister. Bu tüneli
kullanmak için o sertifikayı yüklemen gerekmez. Önce ağın kurallarının VPN veya tünele izin verdiğinden emin ol.

1. **Kurulumu başka bir ağda yap**, örneğin telefonunun hotspot'unda. `fetch` komutu sunucuna SSH ile bağlanır ve
   bu, okul ağında çalışmayabilir.
2. **Okulda önce normal ayarı dene.** Okul ağına bağlanıp `python3 client/client.py test` çalıştır. Her satır
   PASS diyorsa başka bir şey yapman gerekmez.
3. **Kayıtta sertifika hatası (`x509`) görürsen** ağ, Cloudflare'in sertifikasını kendisininkiyle değiştiriyordur ve
   tünel bağlanmayı reddeder. Bu kontrolü kapatabilirsin. Diğer ağa dönüp şunu çalıştır:
   ```sh
   python3 client/client.py fetch --ssh sunucum --insecure-outer-tls
   ```
   macOS'ta bütün sistemi tünelden geçiriyorsan tüneli durdurup `sudo bash reference/macos/install.sh` komutunu
   tekrar çalıştır. Sonra okul ağında testi yeniden yap.

**Kontrolü kapatmanın riski:** ağ, tünelin adresini görebilir ve içindeki trafiği kaydedebilir. Bu trafik yine senin
anahtarınla şifrelidir, ama anahtarın sonradan sızarsa çözülebilir. Girdiğin sitelerin sertifikaları her zamanki gibi
kontrol edilir. Artık gerekmediğinde `fetch` komutunu bu seçenek olmadan çalıştır.

Okuldayken:
- Tailscale dahil diğer VPN'leri kapat. Özel servislerine giden trafiği kendilerine çekebilirler.
- Siteler birden sertifika uyarısı vermeye başlarsa tünel büyük ihtimalle durmuştur. Uyarıyı geçme.
- Tünelin adresi değişirse diğer ağa geçip `fetch` komutunu tekrar çalıştır.
- Ağ tüneli engelliyorsa yöneticisine hangi VPN'e izin verildiğini sor.

## Bilmen gerekenler
- **Anahtarların kimdeyse sunucunu kullanabilir.** Sızarsa sunucuda
  `sudo python3 /usr/local/lib/vps-tunnel/setup.py rotate-keys` çalıştır.
- **Tünel kullandığın görünür.** Bulunduğun ağ Cloudflare tüneline bağlandığını görebilir. Ağın kurallarına uy.
- **Kill switch yok.** Tünel kapanırsa trafiğin normal ağa döner.
- **Tünelin adresi değişebilir.** Sunucu yeniden başlayınca `fetch` komutunu tekrar çalıştır.

Güvenlik sınırlarının tamamı ve kaldırma adımları [İngilizce README](README.md)'de.
