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

```
ulkeler/
  TR_Turkiye/TR_Turkiye.txt      <- her ülke kendi klasöründe
  DE_Germany/DE_Germany.txt
  ...
turkiye_iller/
  00_Ulusal.txt                  <- Türkiye geneli yayın yapan radyolar (TRT, Joy, Kral, Power, Number1...)
  01_Adana.txt                   <- yerel radyolar il il (plaka sırasıyla)
  34_Istanbul.txt
  ...
  99_Il_Belirsiz.txt             <- internet radyoları ve ili anlaşılamayanlar
tum_ulkeler.txt                  <- bütün ülkeler tek dosyada
ekstra_radyolar.txt              <- kendi eklediğin radyolar (sen düzenlersin)
kaynaklar.txt                    <- taranacak web siteleri, her satıra bir site (sen düzenlersin)
kaynaklar/
  site.com.txt                   <- o siteden bulunan çalışan yayınlar
  _DURUM.txt                     <- her siteden kaç yayın çıktı / neden çıkmadı
LISTE.md                         <- ülke ve il listesi, istasyon sayıları, linkler
data/elenenler.txt               <- listeye girmeyenler ve NEDEN girmedikleri
data/radyolar.json / .csv        <- tüm bilgiler
m3u8/                            <- doğrudan MP3/AAC linki OLMAYAN radyolar (Number1, Kral...),
  ulkeler/ turkiye_iller/          ana listelerle aynı düzende ama ayrı klasörde
  tum_ulkeler.txt
```

### Türk radyoları nasıl ayrılıyor?

Sırayla:

1. `ekstra_radyolar.txt`'de elle yazdığın il (ya da `Ulusal`)
2. **Ulusal** radyolar: TRT, Joy, Süper, Metro, Virgin, Kral, Power, Number1, Best FM, Fenomen,
   Show, Radyo D, Kafa, Radyo 7, NTV, Habertürk, Alem FM, Slow Türk... ve bu markaların internet
   kanalları `00_Ulusal.txt`'ye girer. (TRT'nin bölge radyoları — TRT Antalya vb. — kendi ilinde kalır.)
3. Radio Browser'daki il bilgisi
3. Radyo adında geçen il, ilçe ya da üniversite ("Bodrum FM" → Muğla, "ODTÜ" → Ankara)
4. Radyo adındaki plaka kodu ("Radyo 44" → Malatya)

İli anlaşılamayan yerel radyolar ve internet radyoları `99_Il_Belirsiz.txt` dosyasına girer.
Yanlış gruba düşen bir radyoyu `ekstra_radyolar.txt`'ye ili (ya da `Ulusal`) ile yazarak düzeltebilirsin.

### Kendi radyolarını ekleme

`ekstra_radyolar.txt` dosyasını GitHub'da aç (kalem simgesi), her satıra bir radyo yaz:

```
TR | İstanbul | Radyo Adı | https://yayin-adresi/stream.mp3
DE | Radyo Adı | https://yayin-adresi/live.aac
```

### m3u8 (HLS) radyolar

Bazı büyük radyolar (Number1, Kral FM, Kral Pop...) artık sadece m3u8 yayın yapıyor; doğrudan MP3/AAC linkleri yok.
Bu radyolar **ana listelere karışmaz**, `m3u8/` klasöründe aynı düzende (ülke, ulusal, il il) ayrı tutulur.
HLS'i iyi çalan oynatıcılarda (Green Radyo, VLC) kesintisiz çalarlar.

- Aynı radyonun MP3/AAC linki varsa m3u8'i alınmaz (tekrar olmasın).
- TV/video yayınları ve ölü m3u8'ler elenir.
- `ekstra_radyolar.txt`'ye `.m3u8` link yazarsan o radyo otomatik `m3u8/` listelerine girer.

### Kaynak siteler

`kaynaklar.txt` dosyasına her satıra bir web sitesi yaz:

```
https://radyo-sitesi.com
https://baska-site.com | TR
```

Her güncellemede bu siteler taranır, sayfalarda açıkça geçen MP3/AAC yayın linkleri bulunup
tek tek test edilir. Sonuna `| TR` gibi ülke kodu eklersen bulunanlar o ülkenin listesine de girer
(Türkiye ise ulusal / il dosyalarına da dağıtılır).

- Siteler robots.txt kurallarına göre taranır; bot girişini yasaklayan site atlanır.
- Yayını JavaScript ya da uygulama ile açan sitelerden link çıkmaz.
- Her sitenin sonucu ve sebebi `kaynaklar/_DURUM.txt` dosyasında yazar.

### TXT biçimi

Ülke, ulusal ve il dosyaları (`ulkeler/TR_Turkiye/TR_Turkiye.txt`, `turkiye_iller/34_Istanbul.txt`), her satır bir radyo:

```
Radyo Adı | http://yayin-adresi/stream
```

Tüm ülkeler dosyası (`tum_ulkeler.txt`), ülkeler alfabetik sırada:

```
Türkiye | Radyo Adı | http://yayin-adresi/stream
```

Sadece link istersen (`--txt-bicim sadece-link`), her satırda yalnızca yayın adresi olur.

## Kurulum (5 dakika)

1. Dosyaları `arapturk/WORLD-RADIO-BY-GREEN` reposuna yükle: `radyo_topla.py`, `turkiye_iller.py`, `kaynak_siteler.py`,
   `ekstra_radyolar.txt`, `kaynaklar.txt`, `README.md` ve `.github/workflows/guncelle.yml`.
2. Repo'da **Settings → Actions → General** bölümüne git:
   - "Allow all actions" seçili olsun
   - En altta **Workflow permissions → Read and write permissions** seç ve kaydet
3. **Actions** sekmesine gir. Workflow'lar kapalı görünürse yeşil düğmeyle etkinleştir.
4. Soldan **"Radyo listesini güncelle"** → **Run workflow** → **Run workflow**.
5. Tamamlanınca (her yayın test edildiği için 30-60 dk sürebilir) `ulkeler/`, `turkiye_iller/`, `tum_ulkeler.txt` ve `LISTE.md` oluşur. Bundan sonra her gün kendisi çalışır.

## Dosyalara nasıl ulaşırım?

Raw linkler (kendi programın, betiğin veya TV box'ın doğrudan okuyabilir):

```
https://raw.githubusercontent.com/arapturk/WORLD-RADIO-BY-GREEN/main/ulkeler/TR_Turkiye/TR_Turkiye.txt
https://raw.githubusercontent.com/arapturk/WORLD-RADIO-BY-GREEN/main/turkiye_iller/00_Ulusal.txt
https://raw.githubusercontent.com/arapturk/WORLD-RADIO-BY-GREEN/main/turkiye_iller/34_Istanbul.txt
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
python radyo_topla.py --kaynaklar-yok      # kaynaklar.txt'deki siteleri tarama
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
