# 📻 WORLD RADIO BY GREEN

Dünyanın dört bir yanındaki internet radyolarının yayın linklerini toplayan ve
**her gün otomatik güncellenen** M3U çalma listeleri.

Veriler açık ve ücretsiz [Radio Browser](https://www.radio-browser.info) veritabanından gelir.
Sadece son kontrolde **çalışan** yayınlar alınır, aynı linkler tekrar edilmez.

### Sadece doğrudan MP3 / AAC yayın

Listelerdeki her link **doğrudan ses yayınıdır** (Icecast/SHOUTcast MP3 veya AAC).
Şunlar **alınmaz**, çünkü oynatıcıda kesilme ve takılma yapar:

- `.m3u`, `.m3u8`, `.pls`, `.asx`, `.xspf` gibi içinde başka link olan çalma listesi linkleri
- HLS (parça parça gelen m3u8) yayınlar
- Kodeği MP3/AAC olmayan veya bilinmeyen yayınlar (OGG, OPUS, FLAC, WMA...)

Günlük otomatik güncellemede her yayına ayrıca bağlanılır:

- Gerçekten MP3/AAC ses geliyorsa ✅ listeye girer.
- Playlist, HLS, web sayfası, OGG geliyorsa ya da link silinmişse (404) ❌ elenir.
- Bağlanılamıyorsa (zaman aşımı, 403...) listede **tutulur**. Büyük Türk radyoları
  (Number1, Kral, Power...) yurt dışı bağlantıları engeller; GitHub'ın sunucuları
  ABD'de olduğu için bağlanamaz ama Türkiye'den sorunsuz çalışırlar.

Linkler her zaman radyonun kalıcı adresidir; birkaç dakikada süresi dolan
jetonlu (token) adresler yazılmaz.

Aradığın bir radyo listede yoksa `data/elenenler.txt` dosyasında adını ara, neden girmediği yazar.



## Ne üretir?

| Dosya | İçerik |
|---|---|
| `ulkeler/TR_Turkiye.txt` | Her ülke için ayrı TXT (DE_Germany.txt, AZ_Azerbaijan.txt ...) |
| `tum_ulkeler.txt` | Bütün ülkelerin radyoları tek dosyada |
| `LISTE.md` | Ülke ülke istasyon sayıları ve dosya linkleri |
| `data/elenenler.txt` | Listeye girmeyen radyolar ve **neden** girmedikleri |
| `data/radyolar.json` / `.csv` | Ad, link, ülke, dil, tür, bitrate, logo... |

Radyosu olan **bütün ülkeler** için otomatik dosya oluşur.

### TXT biçimi

Ülke dosyası (`ulkeler/TR_Turkiye.txt`), her satır bir radyo:

```
Radyo Adı | http://yayin-adresi/stream
```

Tüm ülkeler dosyası (`tum_ulkeler.txt`), ülkeler alfabetik sırada:

```
Türkiye | Radyo Adı | http://yayin-adresi/stream
```

Sadece link istersen (`--txt-bicim sadece-link`), her satırda yalnızca yayın adresi olur.

## Kurulum (5 dakika)

1. Dosyaları `arapturk/WORLD-RADIO-BY-GREEN` reposuna yükle (`.github/workflows/guncelle.yml` dahil).
2. Repo'da **Settings → Actions → General** bölümüne git:
   - "Allow all actions" seçili olsun
   - En altta **Workflow permissions → Read and write permissions** seç ve kaydet
3. **Actions** sekmesine gir. Workflow'lar kapalı görünürse yeşil düğmeyle etkinleştir.
4. Soldan **"Radyo listesini güncelle"** → **Run workflow** → **Run workflow**.
5. Tamamlanınca (her yayın test edildiği için 30-60 dk sürebilir) `ulkeler/` klasörü, `tum_ulkeler.txt` ve `LISTE.md` oluşur. Bundan sonra her gün kendisi çalışır.

## Dosyalara nasıl ulaşırım?

Raw linkler (kendi programın, betiğin veya TV box'ın doğrudan okuyabilir):

```
https://raw.githubusercontent.com/arapturk/WORLD-RADIO-BY-GREEN/main/ulkeler/TR_Turkiye.txt
https://raw.githubusercontent.com/arapturk/WORLD-RADIO-BY-GREEN/main/tum_ulkeler.txt
```

Actions ilk kez çalıştıktan sonra `LISTE.md` dosyasında bütün ülkelerin linkleri hazır yazılı olur.

## Bilgisayarda / Termux'ta elle çalıştırma

Sadece Python 3 gerekir, ek paket yok.

```bash
python radyo_topla.py                      # tüm dünya
python radyo_topla.py --ulkeler TR,AZ,DE   # sadece seçtiğin ülkeler
python radyo_topla.py --min-bitrate 128    # 128 kbps altını alma
python radyo_topla.py --kontrol            # her yayına bağlanıp gerçekten MP3/AAC mi test et
python radyo_topla.py --kodekler MP3       # sadece MP3 (AAC istemezsen)
python radyo_topla.py --txt-bicim sadece-link   # TXT'de sadece linkler
python radyo_topla.py --m3u                # TXT'lerin yanında M3U de üret
```

## Ayarlar

- **Saat:** `.github/workflows/guncelle.yml` içindeki `cron` satırı (UTC). `17 3 * * *` = her gün 06:17 TR saati.
- **Ek seçenekler:** workflow'daki `python radyo_topla.py $ARGS` satırının sonuna ekle, örneğin
  `--txt-bicim sadece-link` (TXT'de sadece link) veya `--kodekler MP3` (sadece MP3).
- **Tek seferlik deneme:** Actions → Run workflow ekranındaki "ülkeler" kutusuna `TR` yazarsan sadece o ülke çalışır.

## Notlar

- Fork'larda zamanlanmış görevler varsayılan olarak kapalıdır, 3. adımı unutma.
- Tüm dünya ~40-50 bin istasyon eder; JSON dosyası birkaç on MB olabilir. Repo'nun
  büyümesini istemezsen `--ulkeler` ile sınırla.
- Yayın linkleri radyoların kendilerine aittir; bu proje sadece herkese açık linkleri listeler.
