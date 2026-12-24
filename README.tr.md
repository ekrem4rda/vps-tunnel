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

## Bilmen gerekenler
- **Anahtarların kimdeyse sunucunu kullanabilir.** Sızarsa sunucuda
  `sudo python3 /usr/local/lib/vps-tunnel/setup.py rotate-keys` çalıştır.
- **Tünel kullandığın görünür.** Bulunduğun ağ Cloudflare tüneline bağlandığını görebilir. Ağın kurallarına uy.
- **Kill switch yok.** Tünel kapanırsa trafiğin normal ağa döner.
- **Tünelin adresi değişebilir.** Sunucu yeniden başlayınca `fetch` komutunu tekrar çalıştır.

Güvenlik sınırlarının tamamı ve kaldırma adımları [İngilizce README](README.md)'de.
