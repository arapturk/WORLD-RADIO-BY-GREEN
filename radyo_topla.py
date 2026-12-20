#!/usr/bin/env python3
"""
Dünya radyolarının yayın (stream) linklerini toplar.

Kaynak: Radio Browser (https://www.radio-browser.info) — açık, ücretsiz,
topluluk tarafından tutulan radyo veritabanı. API anahtarı gerekmez.

Üretilen dosyalar:
  ulkeler/TR_Turkiye/TR_Turkiye.txt -> her ülke kendi klasöründe (Radyo Adı | link)
  turkiye_iller/00_Ulusal.txt       -> Türkiye geneli yayın yapan radyolar
  turkiye_iller/34_Istanbul.txt     -> Türkiye'nin yerel radyoları il il
  turkiye_iller/99_Il_Belirsiz.txt  -> internet radyoları / ili anlaşılamayanlar
  tum_ulkeler.txt                   -> tüm ülkeler tek TXT (Ülke | Radyo Adı | link)
  data/elenenler.txt                -> listeye girmeyenler ve sebebi
  api/ulkeler.json, api/ulke/TR.json -> Green Radyo uygulamasının okuduğu veri
  m3u8/...                          -> doğrudan MP3/AAC linki olmayan (sadece m3u8) radyolar,
                                       aynı düzende ayrı klasörde (Green Radyo bunları da çalar)

Kendi eklediğin radyolar: ekstra_radyolar.txt (biçimi dosyanın içinde yazar)
Taranacak web siteleri:   kaynaklar.txt (her satıra bir site) -> kaynaklar/<site>.txt
  data/radyolar.json                -> tüm bilgiler (JSON)
  data/radyolar.csv                 -> tüm bilgiler (Excel ile açılabilir)
  LISTE.md                          -> ülke ülke istasyon sayıları ve linkler
  playlists/...m3u                  -> sadece --m3u verilirse

Listeye SADECE doğrudan MP3 / AAC yayın linkleri girer. İçinde başka link
barındıran .m3u / .m3u8 / .pls linkleri ve HLS yayınları alınmaz (bunlar
oynatıcıda kesilme/takılma yapar).

Sadece Python standart kütüphanesini kullanır, ek paket kurmaya gerek yok.

Örnekler:
  python radyo_topla.py
  python radyo_topla.py --ulkeler TR,DE,GB
  python radyo_topla.py --min-bitrate 128 --kontrol
"""

import argparse
import csv
import http.client
import json
import os
import random
import re
import shutil
import socket
import sys
import time
import unicodedata
from datetime import datetime, timedelta, timezone
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

import kaynak_siteler
import logo_bul
import turkiye_iller

USER_AGENT = "DunyaRadyolari/1.0 (github-actions)"
YEDEK_SUNUCULAR = [
    "de1.api.radio-browser.info",
    "de2.api.radio-browser.info",
    "fi1.api.radio-browser.info",
]
SAYFA_BOYUTU = 10000

# Sadece doğrudan ses yayını kabul edilir. Bu uzantılar yayın değil,
# içinde başka link barındıran çalma listesi/HLS dosyalarıdır -> alınmaz.
LISTE_UZANTILARI = (".m3u", ".m3u8", ".pls", ".asx", ".xspf", ".ram", ".wax", ".wvx")
VARSAYILAN_KODEKLER = "MP3,AAC,AAC+"

# --kontrol açıkken sunucunun bildirdiği türün de gerçekten MP3/AAC olması istenir
MP3_TURLERI = ("audio/mpeg", "audio/mp3", "audio/mpeg3", "audio/x-mpeg")
AAC_TURLERI = ("audio/aac", "audio/aacp", "audio/x-aac", "audio/mp4", "audio/x-m4a")


# ----------------------------------------------------------------- API ------

def json_getir(url, timeout=60, deneme=3):
    """URL'den JSON çeker, hata olursa birkaç kez tekrar dener."""
    son_hata = None
    for i in range(deneme):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
            with urllib.request.urlopen(req, timeout=timeout) as yanit:
                return json.loads(yanit.read().decode("utf-8"))
        except Exception as hata:  # ağ hatası, zaman aşımı, bozuk JSON
            son_hata = hata
            time.sleep(2 ** i)
    raise son_hata


def sunuculari_bul():
    """Radio Browser API sunucularını bulur (rastgele sırayla, yük dağılsın)."""
    ozel = os.environ.get("RB_SUNUCU")  # test veya sabit sunucu için
    if ozel:
        return [ozel.rstrip("/")]
    adlar = []
    try:
        veri = json_getir("https://all.api.radio-browser.info/json/servers", timeout=20, deneme=2)
        adlar = sorted({s["name"] for s in veri if s.get("name")})
    except Exception as hata:
        print(f"! Sunucu listesi alınamadı ({hata}), yedek sunucular kullanılıyor")
    if not adlar:
        adlar = list(YEDEK_SUNUCULAR)
    random.shuffle(adlar)
    return ["https://" + ad for ad in adlar]


def api(sunucular, yol, parametreler):
    """Sırayla sunucuları dener; biri çökerse diğerine geçer."""
    sorgu = urllib.parse.urlencode(parametreler)
    son_hata = None
    for sunucu in sunucular:
        try:
            return json_getir(f"{sunucu}{yol}?{sorgu}")
        except Exception as hata:
            print(f"! {sunucu} yanıt vermedi: {hata}")
            son_hata = hata
    raise RuntimeError(f"Hiçbir sunucu yanıt vermedi: {son_hata}")


def istasyonlari_cek(sunucular, ulkeler=None):
    """Tüm istasyonları sayfa sayfa çeker. ulkeler verilirse sadece onları."""
    hepsi = []
    if ulkeler:
        for kod in ulkeler:
            veri = api(sunucular, f"/json/stations/bycountrycodeexact/{kod}",
                       {"hidebroken": "false"})
            print(f"  {kod}: {len(veri)} istasyon")
            hepsi.extend(veri)
        return hepsi

    offset = 0
    while True:
        sayfa = api(sunucular, "/json/stations", {
            "hidebroken": "false",
            "order": "stationuuid",
            "limit": SAYFA_BOYUTU,
            "offset": offset,
        })
        hepsi.extend(sayfa)
        print(f"  {len(hepsi)} istasyon alındı...")
        if len(sayfa) < SAYFA_BOYUTU:
            break
        offset += SAYFA_BOYUTU
    return hepsi


# ------------------------------------------------------------ Temizlik ------

def temiz_metin(deger):
    return " ".join(str(deger or "").split())


def sayi(deger):
    try:
        return int(deger)
    except (TypeError, ValueError):
        return 0


def dogal_sira(metin):
    """'Radyo 5' 'Radyo 10'dan önce gelsin diye sayıları sayı olarak sıralar."""
    return [(0, int(p), "") if p.isdigit() else (1, 0, p)
            for p in re.split(r"(\d+)", metin.casefold()) if p]


def kodek_adi(deger):
    return temiz_metin(deger).upper().replace(" ", "")


def liste_linki_mi(url):
    """Link .m3u/.m3u8/.pls gibi bir çalma listesi mi (doğrudan yayın değil mi)?"""
    yol = urllib.parse.urlparse(url).path.lower().rstrip("/")
    return yol.endswith(LISTE_UZANTILARI)


def url_adaylari(h):
    """
    Denenecek yayın adresleri, öncelik sırasıyla.
    Önce radyonun kendi adresi (url) gelir: url_resolved bazen süresi dakikalar
    içinde dolan jetonlu (token) bir adres olur, kalıcı link olarak işe yaramaz.
    Çalma listesi (.m3u/.pls) uzantılı adresler aday olamaz.
    """
    adaylar = []
    for alan in ("url", "url_resolved"):
        u = temiz_metin(h.get(alan))
        if u.lower().startswith(("http://", "https://")) and not liste_linki_mi(u) and u not in adaylar:
            adaylar.append(u)
    return adaylar


def m3u8_mi(url):
    return bool(re.search(r"\.m3u8(\?|$)", url or "", re.I))


def hls_adaylari(h):
    """m3u8 yayınlar için adaylar: önce radyonun kendi adresi, sonra çözülmüş adres."""
    adaylar = []
    for alan in ("url", "url_resolved"):
        u = temiz_metin(h.get(alan))
        if u.lower().startswith(("http://", "https://")) and u not in adaylar:
            adaylar.append(u)
    return adaylar


def yakin_zamanda_calismis(h, gun=14):
    """Radio Browser'ın 'son başarılı kontrol' zamanı son N gün içinde mi?"""
    zaman = temiz_metin(h.get("lastcheckoktime_iso8601") or h.get("lastcheckoktime"))
    if not zaman:
        return False
    try:
        t = datetime.fromisoformat(zaman.replace("Z", "+00:00").replace(" ", "T"))
        if t.tzinfo is None:
            t = t.replace(tzinfo=timezone.utc)
        return datetime.now(timezone.utc) - t <= timedelta(days=gun)
    except ValueError:
        return False


def duzenle(ham_liste, min_bitrate=0, bozuklari_dahil_et=False, kodekler=None):
    """
    Kayıtları sadeleştirir; bozukları, m3u/HLS linklerini ve tekrarları ayıklar.
    Dönüş: (kabul_edilenler, elenenler)
    """
    kodekler = kodekler or set(VARSAYILAN_KODEKLER.split(","))
    en_iyi = {}  # url -> (oy, kayıt)
    elenen = []

    for h in ham_liste:
        ad = temiz_metin(h.get("name"))
        codec = kodek_adi(h.get("codec"))
        ozet = {
            "ad": ad,
            "ulke_kodu": (temiz_metin(h.get("countrycode")).upper() or "XX")[:2],
            "ulke": temiz_metin(h.get("country")) or "Bilinmeyen",
            "codec": codec or "?",
            "url": temiz_metin(h.get("url_resolved") or h.get("url")),
        }

        def ele(sebep):
            elenen.append(dict(ozet, sebep=sebep))

        if not ad:
            continue
        rb_bozuk = sayi(h.get("lastcheckok")) != 1
        if rb_bozuk and not bozuklari_dahil_et:
            # Radio Browser'ın test sunucuları Avrupa'da. Yurt dışını engelleyen radyolar
            # (Number1, Kral...) ona "bozuk" görünür. Son 14 gün içinde çalışmışsa yine
            # aday yapıp kendimiz test ediyoruz.
            if not yakin_zamanda_calismis(h, gun=14):
                ele("Radio Browser'a göre uzun süredir çalışmıyor")
                continue
        hls = sayi(h.get("hls")) == 1 or any(
            m3u8_mi(temiz_metin(h.get(a))) for a in ("url", "url_resolved"))
        if hls:
            # m3u8 (HLS) yayınlar ayrı listeye gider; video (TV) yayınları alınmaz
            if re.search(r"H\.?264|H\.?265|HEVC|VP\d|VIDEO", codec):
                ele(f"video yayını ({codec})")
                continue
            if codec not in kodekler and codec not in ("", "UNKNOWN"):
                ele(f"kodek MP3/AAC değil ({codec})")
                continue
            adaylar = hls_adaylari(h)
        else:
            if codec not in kodekler:
                ele(f"kodek MP3/AAC değil ({codec or 'bilinmiyor'})")
                continue
            adaylar = url_adaylari(h)
        if not adaylar:
            ele("sadece .m3u/.pls liste linki var")
            continue
        bitrate = sayi(h.get("bitrate"))
        if min_bitrate and bitrate and bitrate < min_bitrate:
            ele(f"bitrate düşük ({bitrate})")
            continue

        kayit = {
            "ad": ad,
            "url": adaylar[0],
            "ulke_kodu": ozet["ulke_kodu"],
            "ulke": ozet["ulke"],
            "bolge": temiz_metin(h.get("state")),
            "dil": temiz_metin(h.get("language")),
            "etiketler": temiz_metin(h.get("tags")),
            "codec": codec,
            "bitrate": bitrate,
            "web_sitesi": temiz_metin(h.get("homepage")),
            "logo": temiz_metin(h.get("favicon")),
            "id": temiz_metin(h.get("stationuuid")),
            "populerlik": sayi(h.get("clickcount")) + sayi(h.get("votes")),
            "_adaylar": adaylar,
            "_rb_bozuk": rb_bozuk,
            "_hls": hls,
        }
        anahtar = kayit["url"].lower().rstrip("/")
        oy = sayi(h.get("votes"))
        if anahtar not in en_iyi or oy > en_iyi[anahtar][0]:
            en_iyi[anahtar] = (oy, kayit)

    liste = [k for _, k in en_iyi.values()]
    liste.sort(key=lambda k: (k["ulke_kodu"], dogal_sira(k["ad"]), k["url"]))
    return liste, elenen


# ------------------------------------------------- İsteğe bağlı kontrol -----

LISTE_TURLERI = ("application/vnd.apple.mpegurl", "application/x-mpegurl", "audio/x-mpegurl",
                 "audio/mpegurl", "audio/x-scpls", "application/pls", "video/x-ms-asf",
                 "application/xspf")


def ses_verisi_mi(b):
    """İlk baytlar MP3 ya da AAC (ADTS) ses verisine benziyor mu?"""
    if b.startswith(b"ID3"):
        return True
    senkron = 0
    for i in range(len(b) - 1):
        if b[i] == 0xFF and (b[i + 1] & 0xE0) == 0xE0:
            senkron += 1
            if senkron >= 3:
                return True
    return False


def yayin_kontrol(url, timeout=10):
    """
    Yayına bağlanıp ne geldiğine bakar. Dönüş: (durum, açıklama)
      "ok"       -> doğrudan MP3/AAC ses geliyor
      "ret"      -> kesin sorun: playlist/HLS/HTML/OGG geliyor ya da link silinmiş (404)
      "belirsiz" -> bağlanılamadı (zaman aşımı, 403, SSL...). Çoğu zaman radyo
                    yurt dışı bağlantıları engellediği içindir; Türkiye'den çalışır.
                    Radio Browser çalışıyor dediği için bunlar listede TUTULUR.
    """
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Icy-MetaData": "0"})
        with urllib.request.urlopen(req, timeout=timeout) as yanit:
            son_url = yanit.geturl()
            if liste_linki_mi(son_url):
                return "ret", "liste linkine yönleniyor (.m3u/.pls)"
            tur = (yanit.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if tur.startswith(LISTE_TURLERI):
                return "ret", f"playlist/HLS veriyor ({tur})"
            veri = yanit.read(4096)
            bas = veri.lstrip()[:16].lower()
            if bas.startswith((b"#extm3u", b"[playlist]", b"http://", b"https://")):
                return "ret", "içerik playlist"
            if bas.startswith((b"<", b"{")):
                return "ret", f"ses yerine web sayfası geliyor ({tur or '?'})"
            if veri.startswith(b"OggS") or veri[4:8] == b"ftyp":
                return "ret", "ses OGG/MP4 kapsayıcı, MP3/AAC değil"
            if tur.startswith(MP3_TURLERI + AAC_TURLERI) or ses_verisi_mi(veri):
                return "ok", ""
            return "ret", f"MP3/AAC ses gelmiyor ({tur or 'tür yok'})"
    except http.client.BadStatusLine as hata:
        if "ICY" in str(hata):  # eski SHOUTcast: "ICY 200 OK" -> doğrudan MP3/AAC
            return "ok", ""
        return "belirsiz", "sunucu yanıtı okunamadı"
    except Exception as hata:
        return hata_sonucu(hata)


def hata_sonucu(hata):
    """Bağlantı hatasını yorumlar: kesin ölü mü (ret), yoksa engel olabilir mi (belirsiz)?"""
    try:
        raise hata
    except urllib.error.HTTPError as hata:
        if hata.code in (404, 410):
            return "ret", f"link silinmiş (HTTP {hata.code})"
        return "belirsiz", f"HTTP {hata.code}"
    except urllib.error.URLError as hata:
        # Sunucu adı hiç bulunamıyorsa (DNS) link kesin ölüdür; yurt dışı engeli böyle görünmez
        if isinstance(hata.reason, socket.gaierror):
            return "ret", "sunucu bulunamadı (adres artık yok)"
        if isinstance(hata.reason, ConnectionRefusedError):
            return "ret", "sunucu bağlantıyı reddediyor (yayın kapalı)"
        return "belirsiz", type(hata.reason).__name__
    except socket.gaierror:
        return "ret", "sunucu bulunamadı (adres artık yok)"
    except Exception as hata:
        return "belirsiz", type(hata).__name__


def hls_kontrol(url, timeout=10):
    """m3u8 yayını kontrol eder: gerçekten bir HLS listesi mi, ses mi (video/TV değil)?"""
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
        with urllib.request.urlopen(req, timeout=timeout) as yanit:
            metin = yanit.read(65536).decode("utf-8", "replace")
        if not metin.lstrip().startswith("#EXTM3U"):
            return "ret", "m3u8 adresi liste döndürmüyor"
        if re.search(r"(?<![a-z0-9])(240|360|480|540|576|720|1080|2160)p(?![a-z0-9])", url, re.I):
            return "ret", "video yayını (TV), radyo değil"
        if "RESOLUTION=" in metin or re.search(r"avc1|hvc1|hev1", metin):
            return "ret", "video yayını (TV), radyo değil"
        return "ok", ""
    except Exception as hata:
        return hata_sonucu(hata)


def kontrol_et(liste, is_parcacigi=64):
    """Her istasyonun adreslerini dener. Dönüş: (kalanlar, elenenler)"""
    print(f"> {len(liste)} yayın tek tek kontrol ediliyor (biraz sürebilir)...")

    def dene(k):
        ilk_sonuc = None
        fonk = hls_kontrol if k.get("_hls") else yayin_kontrol
        for u in k["_adaylar"]:
            durum, aciklama = fonk(u)
            if durum == "ok":
                return "ok", u, ""
            if ilk_sonuc is None or (ilk_sonuc[0] == "ret" and durum == "belirsiz"):
                ilk_sonuc = (durum, u, aciklama)
        return ilk_sonuc

    with ThreadPoolExecutor(max_workers=is_parcacigi) as havuz:
        sonuclar = list(havuz.map(dene, liste))

    kalan, elenen = [], []
    sayac = Counter()
    for k, (durum, u, aciklama) in zip(liste, sonuclar):
        if durum == "belirsiz" and k.get("_rb_bozuk") and k["ulke_kodu"] != "TR":
            durum, aciklama = "ret", "Radio Browser bozuk diyor, biz de bağlanamadık"
        sayac[durum] += 1
        if durum == "ret":
            elenen.append({"ad": k["ad"], "ulke_kodu": k["ulke_kodu"], "ulke": k["ulke"],
                           "codec": k["codec"], "url": u, "sebep": "kontrol: " + aciklama})
        else:
            k["url"] = u  # çalışan aday (yönlendirme varsa bile ORİJİNAL adres yazılır)
            k["dogrulama"] = "dogrulandi" if durum == "ok" else "baglanilamadi"
            kalan.append(k)
    print(f"  {sayac['ok']} doğrulandı, {sayac['belirsiz']} bağlanılamadı ama tutuldu "
          f"(muhtemelen yurt dışı engeli), {sayac['ret']} elendi")
    return kalan, elenen


# ------------------------------------------------------- Ekstra radyolar ---

def ekstra_oku(yol, ulkeler=None):
    """
    ekstra_radyolar.txt satırları:
        TR | İstanbul | Number1 Türk | https://...      (il ile)
        DE | Radyo Adı | https://...                     (il olmadan)
    # ile başlayan satırlar açıklamadır.
    """
    if not os.path.exists(yol):
        return []
    liste = []
    with open(yol, encoding="utf-8-sig") as f:
        for no, satir in enumerate(f, 1):
            satir = satir.strip()
            if not satir or satir.startswith("#"):
                continue
            parca = [temiz_metin(x) for x in satir.split("|")]
            linkler = [u for u in re.split(r"[\s,]+", parca[-1]) if u] if parca else []
            if len(parca) not in (3, 4) or not linkler or not all(
                    u.lower().startswith(("http://", "https://")) for u in linkler):
                print(f"! ekstra_radyolar.txt {no}. satır anlaşılamadı, atlandı: {satir[:60]}")
                continue
            kod = parca[0].upper()[:2]
            if ulkeler and kod not in ulkeler:
                continue
            liste.append({
                "ad": parca[-2], "url": linkler[0], "ulke_kodu": kod, "ulke": kod,
                "bolge": parca[1] if len(parca) == 4 else "", "dil": "", "etiketler": "",
                "codec": "?", "bitrate": 0, "web_sitesi": "", "logo": "", "id": f"ekstra-{no}",
                "_adaylar": linkler, "_elle_il": parca[1] if len(parca) == 4 else "",
                "_hls": m3u8_mi(linkler[0]),
            })
    print(f"  ekstra_radyolar.txt: {len(liste)} radyo eklendi")
    return liste


def birlestir(liste, ekstra):
    """Ekstra radyoları ekler; aynı link varsa elle yazılan (ekstra) kazanır."""
    ulke_adi = {}
    for k in liste:
        ulke_adi.setdefault(k["ulke_kodu"], k["ulke"])
    sozluk = {k["url"].lower().rstrip("/"): k for k in liste}
    for e in ekstra:
        e["ulke"] = ulke_adi.get(e["ulke_kodu"], e["ulke_kodu"])
        anahtar = e["url"].lower().rstrip("/")
        eski = sozluk.get(anahtar)
        if eski:  # Radio Browser'daki bilgileri (logo vb.) koru, adı/ili elle yazılandan al
            eski.update(ad=e["ad"], _elle_il=e["_elle_il"], _hls=e["_hls"])
        else:
            sozluk[anahtar] = e
    sonuc = list(sozluk.values())
    sonuc.sort(key=lambda k: (k["ulke_kodu"], dogal_sira(k["ad"]), k["url"]))
    return sonuc


# ------------------------------------------------ Tekilleştirme ve vitrin ---

_GURULTU = {"radyo", "radio", "fm", "turkey", "turkiye", "tr", "the", "official", "resmi",
            "canli", "live", "online", "hd", "web", "stream", "yayin", "dinle"}


def ad_anahtari(ad):
    """
    Aynı radyonun farklı yazımlarını tek anahtara indirir:
    'KRAL POP RADYO', 'Kral Pop', 'KralPop'  -> 'kralpop'
    'Süper FM 99.9', 'Süper Fm'              -> 'super'
    """
    s = turkiye_iller.sadelestir(ad)
    s = re.sub(r"\b(8[7-9]|9\d|10[0-8]) \d\b", " ", s)  # frekans (99.9)
    kelimeler = []
    for w in s.split():
        w = re.sub(r"^(radyo|radio)(?=[a-z0-9])", "", w)
        if len(w) > 6:
            w = re.sub(r"(radyo|radio)$", "", w)
        if len(w) > 4:
            w = re.sub(r"fm$", "", w)
        if w and w not in _GURULTU:
            kelimeler.append(w)
    anahtar = "".join(kelimeler)
    return anahtar or s.replace(" ", "")


def konum_anahtari(k):
    if k["ulke_kodu"] == "TR":
        tur, il = turkiye_iller.siniflandir(k["ad"], k["url"], k.get("bolge", ""),
                                            k.get("etiketler", ""), k.get("_elle_il", ""))
        return il[1] if il else ("Ulusal" if tur == "ulusal" else "")
    return turkiye_iller.sadelestir(k.get("bolge", ""))


def _puan(k):
    return ((k.get("dogrulama") == "dogrulandi") * 10 ** 7
            + bool(k.get("logo")) * 10 ** 6
            + min(sayi(k.get("bitrate")), 320) * 1000
            + min(sayi(k.get("populerlik")), 999))


def _guzel_ad(adlar):
    """Aynı radyonun adlarından en düzgün yazılanı seçer (TAMAMI BÜYÜK olmayan, en sık geçen)."""
    sayac = Counter(adlar)

    def anahtar(a):
        kotu_yazim = bool(re.search(r"\b(Fm|fM|fm)\b", a))       # "Süper Fm" yerine "Süper FM"
        bitisik = " " not in a.strip()                              # "KralPop" yerine "Kral Pop"
        return (a.isupper(), kotu_yazim, bitisik, -sayac[a], len(a))
    return sorted(sayac, key=anahtar)[0]


# Türk radyolarının adlarında sık geçen İngilizce kelimeler: bunlar "KİSS" değil "KISS" yazılır
INGILIZCE = {
    "kiss", "virgin", "power", "radio", "hit", "hits", "music", "best", "mix", "love", "joy",
    "metro", "show", "dance", "number", "one", "deep", "city", "club", "clubbin", "live", "gold",
    "classic", "classics", "jazz", "rock", "pop", "chill", "lounge", "star", "fresh", "fun", "line",
    "light", "magic", "time", "world", "kids", "smile", "flash", "fm", "plus", "max", "station",
    "slow", "trend", "mood", "vibe", "vibes", "urban", "hip", "hop", "rap", "lite", "life", "dream",
    "home", "radio's", "viva", "virgin's", "capital", "heart", "smooth", "relax", "party",
}


def buyuk_harf(ad, ulke_kodu):
    """Radyo adını BÜYÜK HARFE çevirir; Türk radyolarında Türkçe kurala göre (i->İ, ı->I)."""
    if ulke_kodu not in ("TR", "AZ"):
        return " ".join(ad.upper().split())
    kelimeler = []
    for w in ad.split():
        ing = w.replace("İ", "I").replace("ı", "i").lower()
        if ing.strip(".,!?'\"()-") in INGILIZCE:
            kelimeler.append(ing.upper())
        else:
            kelimeler.append(w.replace("i", "İ").replace("ı", "I").upper())
    return " ".join(kelimeler)


def tekillestir(liste):
    """Aynı radyonun kopyalarını birleştirir: en iyi link ana link olur, diğerleri yedek."""
    # Aynı ülkede aynı adlı radyolar tek radyo olur (konumları farklı yazılmış olsa bile)
    gruplar = defaultdict(list)
    for k in liste:
        gruplar[(k["ulke_kodu"], ad_anahtari(k["ad"]))].append(k)

    sonuc = []
    for kopyalar in gruplar.values():
        kopyalar.sort(key=_puan, reverse=True)
        ana = dict(kopyalar[0])
        # Konumu bilinmiyorsa, konumu bilinen kopyadan al (en çok geçen konum)
        if not konum_anahtari(ana):
            konumlu = [k for k in kopyalar if konum_anahtari(k)]
            if konumlu:
                sik = Counter(konum_anahtari(k) for k in konumlu).most_common(1)[0][0]
                ornek = next(k for k in konumlu if konum_anahtari(k) == sik)
                for alan in ("bolge", "_elle_il", "etiketler"):
                    if ornek.get(alan):
                        ana[alan] = ornek[alan]
        ana["ad"] = buyuk_harf(_guzel_ad([k["ad"] for k in kopyalar]), ana["ulke_kodu"])
        if not ana.get("logo"):
            ana["logo"] = next((k["logo"] for k in kopyalar if k.get("logo")), "")
        etiketler = []
        for k in kopyalar:
            for e in (k.get("etiketler") or "").split(","):
                e = e.strip()
                if e and e not in etiketler:
                    etiketler.append(e)
        ana["etiketler"] = ",".join(etiketler[:12])
        ana["populerlik"] = sum(sayi(k.get("populerlik")) for k in kopyalar)
        yedek = []
        for k in kopyalar[1:]:
            if k["url"] != ana["url"] and k["url"] not in yedek:
                yedek.append(k["url"])
        ana["yedekler"] = yedek[:4]
        sonuc.append(ana)
    sonuc.sort(key=lambda k: (k["ulke_kodu"], dogal_sira(k["ad"]), k["url"]))
    return sonuc


TURLER = [
    ("Arabesk", ["arabesk", "damar", "fantezi", "gozyasi", "efkar"]),
    ("Türkü", ["turku", "turkuler", "halk", "folk", "yoresel", "oyun havasi", "bozlak", "uzun hava"]),
    ("Pop", ["pop"]),
    ("Rock", ["rock", "metal", "alternative", "alternatif"]),
    ("Haber", ["haber", "news", "gundem", "bloomberg", "habertürk", "ntv"]),
    ("Spor", ["spor", "sport", "sports", "mac", "lig"]),
    ("Dini", ["dini", "islam", "islamic", "kuran", "quran", "ilahi", "religious", "christian",
              "meal", "mevlana", "hidayet", "diyanet", "nur", "mekke"]),
    ("Klasik", ["klasik", "classical", "opera", "senfoni"]),
    ("Caz", ["caz", "jazz", "blues", "soul"]),
    ("Dans", ["dance", "dans", "electronic", "electro", "house", "techno", "club", "clubbin",
              "edm", "trance", "deep"]),
    ("Slow", ["slow", "akustik", "acoustic", "lounge", "chill", "romantik", "love", "ask"]),
    ("Nostalji", ["nostalji", "90lar", "90s", "80s", "70s", "oldies", "retro", "gold", "45lik",
                  "doksanlar", "eski"]),
    ("Rap", ["rap", "hip hop", "hiphop", "rnb", "r b"]),
    ("Sanat Müziği", ["sanat", "tsm", "fasil", "musiki"]),
    ("Yabancı Hit", ["hits", "hit", "yabanci", "foreign", "top 40", "top40", "english", "international"]),
]
_TUR_DESEN = [(ad, re.compile(r"\b(" + "|".join(re.escape(turkiye_iller.sadelestir(k)) for k in kel) + r")\b"))
              for ad, kel in TURLER]


def tur_bul(k):
    """Radyonun tarzı: etiketlerden ve adından (ör. 'Pop · Slow')."""
    metin = turkiye_iller.sadelestir(k["ad"] + " " + (k.get("etiketler") or ""))
    bulunan = [ad for ad, desen in _TUR_DESEN if desen.search(metin)]
    return " · ".join(bulunan[:2])


def frekanslari_oku(yol):
    """frekanslar.txt: 'Radyo Adı | Şehir | 98.6 FM' -> {ad_anahtari: (şehir, frekans)}"""
    sozluk = {}
    if not os.path.exists(yol):
        return sozluk
    with open(yol, encoding="utf-8-sig") as f:
        for satir in f:
            satir = satir.strip()
            if not satir or satir.startswith("#"):
                continue
            p = [temiz_metin(x) for x in satir.split("|")]
            if len(p) >= 3 and p[0]:
                sozluk[ad_anahtari(p[0])] = (p[1], p[2])
    return sozluk


def konum_yazisi(k, frekanslar):
    """Radyo ekranındaki konum satırı: 'İstanbul · 98.6 FM', 'Muğla', 'Web Radyo'..."""
    sehir, frekans = frekanslar.get(ad_anahtari(k["ad"]), ("", ""))
    if not frekans:
        m = re.search(r"\b(8[7-9]|9\d|10[0-8])[.,](\d)\b", k["ad"])
        if m:
            frekans = f"{m.group(1)}.{m.group(2)} FM"
    il = k.get("il", "")
    if not sehir:
        if k["ulke_kodu"] == "TR":
            sehir = il if il not in ("", "Ulusal") else ""
        else:
            sehir = k.get("bolge", "")
    if frekans:
        return f"{sehir} · {frekans}" if sehir else frekans, sehir, frekans
    if k["ulke_kodu"] == "TR":
        if il == "Ulusal":
            return "Ulusal radyo", sehir, ""
        if il == "":
            return "Web Radyo", sehir, ""
        return sehir, sehir, ""
    return (sehir or k.get("ulke", "")), sehir, ""


def vitrin_oku(yol):
    """vitrin.txt: '[Hat Başlığı | kural]' satırı ve altında radyo adları."""
    hatlar = []
    if not os.path.exists(yol):
        return hatlar
    with open(yol, encoding="utf-8-sig") as f:
        for satir in f:
            satir = satir.strip()
            if not satir or satir.startswith("#"):
                continue
            m = re.match(r"^\[(.+)\]$", satir)
            if m:
                parca = [temiz_metin(x) for x in m.group(1).split("|")]
                hatlar.append({"baslik": parca[0], "kural": parca[1] if len(parca) > 1 else "", "adlar": []})
            elif hatlar:
                hatlar[-1]["adlar"].append(satir)
    return hatlar


def vitrin_olustur(hatlar, tr_istasyonlar, adet=10):
    """Her hat: önce vitrin.txt'deki adlar, eksik kalırsa kurala uyan en popüler radyolar."""
    anahtarla = {}
    for s in sorted(tr_istasyonlar, key=lambda s: (s["hls"], -s.get("pop", 0))):
        anahtarla.setdefault(ad_anahtari(s["ad"]), s)
    sonuc = []
    for hat in hatlar:
        secilen, gorulen = [], set()
        for ad in hat["adlar"]:
            s = anahtarla.get(ad_anahtari(ad))
            if s and s["url"] not in gorulen:
                secilen.append(s)
                gorulen.add(s["url"])
        kural = turkiye_iller.sadelestir(hat["kural"])
        if len(secilen) < adet and kural:
            adaylar = [s for s in tr_istasyonlar if s["url"] not in gorulen]
            if kural != "populer":
                adaylar = [s for s in adaylar if kural in turkiye_iller.sadelestir(s.get("tur", ""))]
            adaylar.sort(key=lambda s: (not s.get("logo"), s["hls"], -s.get("pop", 0)))
            for s in adaylar:
                if len(secilen) >= adet:
                    break
                secilen.append(s)
                gorulen.add(s["url"])
        if secilen:
            sonuc.append({"baslik": hat["baslik"], "istasyonlar": secilen[:adet]})
    return sonuc


# ------------------------------------------------------------- Çıktılar -----

def dosya_adi(kod, ulke):
    """'TR', 'Türkiye' -> 'TR_Turkiye' (link içinde sorun çıkarmayan, Türkçe karaktersiz ad)."""
    ad = unicodedata.normalize("NFKD", ulke.replace("ı", "i").replace("İ", "I"))
    ad = ad.encode("ascii", "ignore").decode("ascii")
    ad = re.sub(r"[^A-Za-z0-9]+", "_", ad).strip("_")[:40].rstrip("_")
    return f"{kod}_{ad}" if ad else kod


def txt_satiri(k, bicim, ulke_dahil=False):
    if bicim == "sadece-link":
        return k["url"]
    parcalar = [k["ad"].replace("|", "/"), k["url"]]
    if ulke_dahil:
        parcalar.insert(0, k["ulke"].replace("|", "/"))
    return " | ".join(parcalar)


def txt_yaz(yol, satirlar):
    with open(yol, "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(satirlar) + ("\n" if satirlar else ""))


def m3u_ozellik(deger):
    return deger.replace('"', "'")


def m3u_yaz(yol, liste):
    with open(yol, "w", encoding="utf-8", newline="\n") as f:
        f.write("#EXTM3U\n")
        for k in liste:
            f.write(
                f'#EXTINF:-1 tvg-id="{m3u_ozellik(k["id"])}" '
                f'tvg-logo="{m3u_ozellik(k["logo"])}" '
                f'group-title="{m3u_ozellik(k["ulke"])}",{k["ad"]}\n'
                f'{k["url"]}\n'
            )


def raw_link(goreli_yol):
    """GitHub Actions içinde çalışıyorsa doğrudan açılabilir raw linki üretir."""
    repo = os.environ.get("GITHUB_REPOSITORY")
    dal = os.environ.get("GITHUB_REF_NAME", "main")
    if not repo:
        return None
    return f"https://raw.githubusercontent.com/{repo}/{dal}/{goreli_yol}"


def gruplari_hazirla(liste):
    """Türk radyolarının ilini bulur, ülkelere ve illere göre gruplar."""
    for k in liste:
        k.pop("_adaylar", None)
        k.pop("_rb_bozuk", None)
        k.pop("_hls", None)
        elle = k.pop("_elle_il", "")
        if k["ulke_kodu"] == "TR":
            tur, il = turkiye_iller.siniflandir(k["ad"], k["url"], k.get("bolge", ""),
                                                k.get("etiketler", ""), elle)
            k["il"] = il[1] if il else ("Ulusal" if tur == "ulusal" else "")
            k["_il"] = (tur, il)
        else:
            k["il"] = ""

    gruplar = defaultdict(list)
    for k in liste:
        gruplar[k["ulke_kodu"]].append(k)
    ulke_adlari = {kod: Counter(k["ulke"] for k in ist).most_common(1)[0][0]
                   for kod, ist in gruplar.items()}
    for k in liste:
        k["ulke"] = ulke_adlari[k["ulke_kodu"]]
    sira = sorted(gruplar, key=lambda c: (ulke_adlari[c].casefold(), c))

    il_gruplari = defaultdict(list)
    il_gosterim = {turkiye_iller.ULUSAL_DOSYA: "🇹🇷 Ulusal",
                   turkiye_iller.BELIRSIZ_DOSYA: "İli belirsiz / internet radyosu"}
    for k in gruplar.get("TR", []):
        tur, il = k.pop("_il", ("belirsiz", None))
        if tur == "il":
            dosya = turkiye_iller.il_dosya_adi(*il)
            il_gosterim[dosya] = f"{il[0]:02d} {il[1]}"
        elif tur == "ulusal":
            dosya = turkiye_iller.ULUSAL_DOSYA
        else:
            dosya = turkiye_iller.BELIRSIZ_DOSYA
        il_gruplari[dosya].append(k)
    for k in liste:
        k.pop("_il", None)
    return gruplar, ulke_adlari, sira, il_gruplari, il_gosterim


def listeleri_yaz(liste, klasor, alt, txt_bicim, m3u_de):
    """
    Ülke ve il listelerini yazar. alt="" -> ana klasör (MP3/AAC), alt="m3u8" -> m3u8/ klasörü.
    Dönüş: LISTE.md için özet bilgiler.
    """
    kok = os.path.join(klasor, alt) if alt else klasor
    onek = f"{alt}/" if alt else ""
    for ad in ("ulkeler", "turkiye_iller", "playlists"):
        shutil.rmtree(os.path.join(kok, ad), ignore_errors=True)
    gruplar, ulke_adlari, sira, il_gruplari, il_gosterim = gruplari_hazirla(liste)
    if not liste:
        if alt:
            shutil.rmtree(kok, ignore_errors=True)
        return None
    os.makedirs(os.path.join(kok, "ulkeler"), exist_ok=True)

    # Her ülke kendi klasöründe:  ulkeler/TR_Turkiye/TR_Turkiye.txt
    dosyalar = {}
    for kod in sira:
        ad = dosya_adi(kod, ulke_adlari[kod])
        dosyalar[kod] = f"{onek}ulkeler/{ad}/{ad}.txt"
        os.makedirs(os.path.join(kok, "ulkeler", ad), exist_ok=True)
        txt_yaz(os.path.join(klasor, dosyalar[kod]), [txt_satiri(k, txt_bicim) for k in gruplar[kod]])

    # Türkiye: ulusal + il il
    if il_gruplari:
        os.makedirs(os.path.join(kok, "turkiye_iller"), exist_ok=True)
        for dosya, istasyonlar in il_gruplari.items():
            txt_yaz(os.path.join(kok, "turkiye_iller", f"{dosya}.txt"),
                    [txt_satiri(k, txt_bicim) for k in istasyonlar])

    # Tüm ülkeler tek dosyada
    tum = [txt_satiri(k, txt_bicim, ulke_dahil=True) for kod in sira for k in gruplar[kod]]
    txt_yaz(os.path.join(kok, "tum_ulkeler.txt"), tum)

    if m3u_de:
        os.makedirs(os.path.join(kok, "playlists", "ulkeler"), exist_ok=True)
        m3u_yaz(os.path.join(kok, "playlists", "tum_ulkeler.m3u"), [k for c in sira for k in gruplar[c]])
        for kod in sira:
            m3u_yaz(os.path.join(kok, "playlists", "ulkeler", f"{dosya_adi(kod, ulke_adlari[kod])}.m3u"),
                    gruplar[kod])
        if il_gruplari:
            os.makedirs(os.path.join(kok, "playlists", "turkiye_iller"), exist_ok=True)
            for dosya, istasyonlar in il_gruplari.items():
                m3u_yaz(os.path.join(kok, "playlists", "turkiye_iller", f"{dosya}.m3u"), istasyonlar)

    return {"onek": onek, "gruplar": gruplar, "ulke_adlari": ulke_adlari, "sira": sira,
            "dosyalar": dosyalar, "il_gruplari": il_gruplari, "il_gosterim": il_gosterim}


def liste_md_bolumu(ozet, baslik, aciklama):
    o, satirlar = ozet, []
    toplam = sum(len(v) for v in o["gruplar"].values())
    tum = f"{o['onek']}tum_ulkeler.txt"
    satirlar += [f"## {baslik}", "", f"Toplam **{toplam}** istasyon, **{len(o['gruplar'])}** ülke. {aciklama}", "",
                 f"Tüm ülkeler tek dosyada: [{tum}]({raw_link(tum) or tum})", ""]
    il = o["il_gruplari"]
    if il:
        ozel = {turkiye_iller.ULUSAL_DOSYA, turkiye_iller.BELIRSIZ_DOSYA}
        satirlar += [f"### Türkiye — Ulusal ve İl İl", "",
                     f"Ulusal: **{len(il.get(turkiye_iller.ULUSAL_DOSYA, []))}** · "
                     f"İllere ayrılan: **{sum(len(v) for d, v in il.items() if d not in ozel)}** radyo, "
                     f"**{len([d for d in il if d not in ozel])}** il · "
                     f"İli belirsiz: **{len(il.get(turkiye_iller.BELIRSIZ_DOSYA, []))}**", "",
                     "| İl | İstasyon | Dosya |", "|---|---:|---|"]
        for dosya in sorted(il):
            yol = f"{o['onek']}turkiye_iller/{dosya}.txt"
            satirlar.append(f"| {o['il_gosterim'][dosya]} | {len(il[dosya])} | [{dosya}.txt]({raw_link(yol) or yol}) |")
        satirlar.append("")
    satirlar += ["### Ülkeler", "", "| Kod | Ülke | İstasyon | Dosya |", "|---|---|---:|---|"]
    for kod in o["sira"]:
        yol = o["dosyalar"][kod]
        satirlar.append(f"| {kod} | {o['ulke_adlari'][kod]} | {len(o['gruplar'][kod])} | "
                        f"[{os.path.basename(yol)}]({raw_link(yol) or yol}) |")
    return satirlar + [""]


def api_yaz(klasor, liste, hls_liste):
    """
    Green Radyo uygulaması için küçük JSON dosyaları:
      api/ulkeler.json      -> [{"kod","ad","sayi"}]
      api/ulke/TR.json      -> [{"ad","url","hls","logo","codec","bitrate","il","p"}]
    (p: Türk radyoları için il plaka kodu; ulusal ve belirsiz için 0)
    """
    api = os.path.join(klasor, "api")
    shutil.rmtree(api, ignore_errors=True)
    os.makedirs(os.path.join(api, "ulke"), exist_ok=True)
    plaka = {il: p for p, il, _ in turkiye_iller.ILLER}
    kok = os.path.dirname(os.path.abspath(__file__))
    frekanslar = frekanslari_oku(os.path.join(kok, "frekanslar.txt"))
    ulkeler = defaultdict(list)
    ulke_adi = {}
    # Bölge adlarının yazım farklarını birleştir: "berlin", "Berlin " -> "Berlin"
    bolge_yazim = defaultdict(Counter)
    for k in list(liste) + list(hls_liste):
        b = temiz_metin(k.get("bolge", ""))
        if b and k["ulke_kodu"] != "TR":
            bolge_yazim[(k["ulke_kodu"], turkiye_iller.sadelestir(b))][b] += 1

    def bolge_adi(k):
        b = temiz_metin(k.get("bolge", ""))
        if not b or k["ulke_kodu"] == "TR":
            return ""
        yazimlar = bolge_yazim[(k["ulke_kodu"], turkiye_iller.sadelestir(b))]
        en_iyi = sorted(yazimlar, key=lambda a: (a.isupper() or a.islower(), -yazimlar[a]))[0]
        return en_iyi if not en_iyi.islower() else en_iyi.title()

    hls_idler = {id(k) for k in hls_liste}
    for k in list(liste) + list(hls_liste):
        ulke_adi.setdefault(k["ulke_kodu"], k["ulke"])
        ulkeler[k["ulke_kodu"]].append({
            "ad": k["ad"], "url": k["url"], "hls": id(k) in hls_idler or m3u8_mi(k["url"]),
            "logo": k.get("logo", ""), "codec": k.get("codec", ""), "bitrate": k.get("bitrate", 0),
            "il": k.get("il", ""), "p": plaka.get(k.get("il", ""), 0),
            "tur": tur_bul(k), "konum": konum_yazisi(k, frekanslar)[0],
            "pop": sayi(k.get("populerlik")), "yedek": k.get("yedekler", []),
            "b": bolge_adi(k),
        })
    ozet = []
    for kod, istasyonlar in ulkeler.items():
        istasyonlar.sort(key=lambda x: (x["hls"], dogal_sira(x["ad"])))
        with open(os.path.join(api, "ulke", f"{kod}.json"), "w", encoding="utf-8") as f:
            json.dump(istasyonlar, f, ensure_ascii=False, separators=(",", ":"))
        ozet.append({"kod": kod, "ad": ulke_adi.get(kod, kod), "sayi": len(istasyonlar)})
    ozet.sort(key=lambda x: x["ad"].casefold())
    with open(os.path.join(api, "ulkeler.json"), "w", encoding="utf-8") as f:
        json.dump(ozet, f, ensure_ascii=False, separators=(",", ":"))

    # Ana ekrandaki hatlar (Türkiye Top 10, Pop, Arabesk, Yabancı...)
    vitrin = vitrin_olustur(vitrin_oku(os.path.join(kok, "vitrin.txt")), ulkeler.get("TR", []))
    with open(os.path.join(api, "vitrin.json"), "w", encoding="utf-8") as f:
        json.dump(vitrin, f, ensure_ascii=False, separators=(",", ":"))


def ciktilari_yaz(liste, klasor, txt_bicim="ad-link", m3u_de=False, elenenler=(), kaynak_sonuclari=(),
                  hls_liste=()):
    veri = os.path.join(klasor, "data")
    os.makedirs(veri, exist_ok=True)
    kaynak_klasoru = os.path.join(klasor, "kaynaklar")
    shutil.rmtree(kaynak_klasoru, ignore_errors=True)

    # 1) MP3/AAC listeleri (ana klasör)  2) m3u8 listeleri (m3u8/ klasörü)
    ozet = listeleri_yaz(liste, klasor, "", txt_bicim, m3u_de)
    hls_liste = list(hls_liste)
    hls_ozet = listeleri_yaz(hls_liste, klasor, "m3u8", txt_bicim, m3u_de)

    # 2b) Uygulama için api/ klasörü
    api_yaz(klasor, liste, hls_liste)

    # 3) Ham veri
    for ad, l in (("radyolar", liste), ("radyolar_m3u8", hls_liste)):
        with open(os.path.join(veri, f"{ad}.json"), "w", encoding="utf-8") as f:
            json.dump(l, f, ensure_ascii=False, separators=(",", ":"))
    with open(os.path.join(veri, "radyolar.csv"), "w", encoding="utf-8-sig", newline="") as f:
        alanlar = list(liste[0].keys()) if liste else ["ad", "url"]
        yazici = csv.DictWriter(f, fieldnames=alanlar, extrasaction="ignore")
        yazici.writeheader()
        yazici.writerows(liste)

    # 4) Kaynak sitelerden bulunanlar:  kaynaklar/site.txt  +  kaynaklar/_DURUM.txt
    if kaynak_sonuclari:
        os.makedirs(kaynak_klasoru, exist_ok=True)
        durum = []
        for site, bulunan, notu in kaynak_sonuclari:
            if bulunan:
                txt_yaz(os.path.join(kaynak_klasoru, re.sub(r"[^A-Za-z0-9._-]+", "_", site) + ".txt"),
                        [f"{ad.replace('|', '/')} | {link}" for ad, link, _ in bulunan])
            durum.append(f"{site} | {len(bulunan)} yayın" + (f" | {notu}" if notu else ""))
        txt_yaz(os.path.join(kaynak_klasoru, "_DURUM.txt"), durum)

    # 5) Elenenler raporu
    elenenler = sorted(elenenler, key=lambda e: (e["ulke"].casefold(), dogal_sira(e["ad"])))
    txt_yaz(os.path.join(veri, "elenenler.txt"),
            [" | ".join([e["ulke"], e["ad"].replace("|", "/"), e["sebep"], e["url"]]) for e in elenenler])

    # 6) LISTE.md
    satirlar = ["# Dünya Radyoları", ""]
    if ozet:
        satirlar += liste_md_bolumu(ozet, "MP3 / AAC Radyolar", "Tüm linkler doğrudan MP3/AAC yayındır.")
    if hls_ozet:
        satirlar += liste_md_bolumu(hls_ozet, "m3u8 (HLS) Radyolar",
                                    "Doğrudan MP3/AAC linki olmayan radyolar. HLS destekleyen oynatıcılarda "
                                    "(Green Radyo, VLC, ExoPlayer) çalar.")
    with open(os.path.join(klasor, "LISTE.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(satirlar) + "\n")

    return len(ozet["gruplar"]) if ozet else 0


# ----------------------------------------------------------------- Ana ------

def main():
    p = argparse.ArgumentParser(description="Dünya radyolarının yayın linklerini toplar.")
    p.add_argument("--ulkeler", help="Sadece bu ülkeler, virgülle: TR,DE,GB")
    p.add_argument("--min-bitrate", type=int, default=0, help="Bu kbps altını alma (örn. 128)")
    p.add_argument("--kodekler", default=VARSAYILAN_KODEKLER,
                   help="İzin verilen kodekler, virgülle (varsayılan: MP3,AAC,AAC+). Sadece MP3: --kodekler MP3")
    p.add_argument("--kontrol", action="store_true",
                   help="Her yayına bağlanıp gerçekten MP3/AAC ses geldiğini doğrula (yavaş ama en güvenli)")
    p.add_argument("--bozuklar-dahil", action="store_true", help="Son kontrolde çalışmayanları da al")
    p.add_argument("--txt-bicim", choices=["ad-link", "sadece-link"], default="ad-link",
                   help="TXT satır biçimi: 'Radyo Adı | link' (varsayılan) veya sadece link")
    p.add_argument("--m3u", action="store_true", help="TXT'lerin yanında M3U listeleri de üret")
    p.add_argument("--logo-arama-yok", action="store_true", help="Logosu olmayan radyolar için web sitelerini tarama")
    p.add_argument("--kaynaklar-yok", action="store_true", help="kaynaklar.txt'deki siteleri tarama")
    p.add_argument("--cikti", default=".", help="Çıktı klasörü (varsayılan: bulunduğun klasör)")
    a = p.parse_args()

    ulkeler = [u.strip().upper() for u in a.ulkeler.split(",")] if a.ulkeler else None

    print("> API sunucuları aranıyor...")
    sunucular = sunuculari_bul()
    print(f"  {len(sunucular)} sunucu bulundu")

    print("> İstasyonlar çekiliyor...")
    ham = istasyonlari_cek(sunucular, ulkeler)
    print(f"  Ham kayıt: {len(ham)}")

    kodekler = {kodek_adi(k) for k in a.kodekler.split(",") if k.strip()}
    liste, elenenler = duzenle(ham, a.min_bitrate, a.bozuklar_dahil, kodekler)
    print(f"  Temizlenmiş (sadece {', '.join(sorted(kodekler))}, m3u/HLS yok, tekrarsız): {len(liste)}")

    ekstra_yol = os.path.join(os.path.dirname(os.path.abspath(__file__)), "ekstra_radyolar.txt")
    liste = birlestir(liste, ekstra_oku(ekstra_yol, ulkeler))

    if not a.kontrol:
        liste = [k for k in liste if not k.get("_rb_bozuk") or k["ulke_kodu"] == "TR"]

    if a.kontrol:
        liste, kontrol_elenen = kontrol_et(liste)
        elenenler.extend(kontrol_elenen)
        # yönlendirmeyle aynı adrese düşenleri tekrar ayıkla
        goruldu, tekil = set(), []
        for k in liste:
            anahtar = k["url"].lower().rstrip("/")
            if anahtar not in goruldu:
                goruldu.add(anahtar)
                tekil.append(k)
        liste = tekil

    # Kaynak siteler (kaynaklar.txt)
    kaynak_sonuclari = []
    kaynak_yol = os.path.join(os.path.dirname(os.path.abspath(__file__)), "kaynaklar.txt")
    kaynaklar = kaynak_siteler.kaynaklari_oku(kaynak_yol)
    if kaynaklar and not a.kaynaklar_yok:
        print(f"> {len(kaynaklar)} kaynak site taranıyor...")
        eklenecek = []
        for site_url, ulke_kodu in kaynaklar:
            if ulkeler and ulke_kodu and ulke_kodu not in ulkeler:
                continue
            u = urllib.parse.urlparse(kaynak_siteler.github_raw(site_url))
            site = u.netloc.replace("www.", "") or site_url
            if kaynak_siteler.m3u_mu(kaynak_siteler.github_raw(site_url)):
                # "raw.githubusercontent.com" yerine "kullanici_depo_dosya" gibi okunur ad
                parca = [x for x in u.path.split("/") if x]
                site = "_".join(parca[:2] + parca[-1:]) if len(parca) >= 3 else (parca[-1] if parca else site)
            try:
                bulunan, notu = kaynak_siteler.site_tara(site_url, yayin_kontrol)
            except Exception as hata:
                bulunan, notu = [], f"taranamadı: {type(hata).__name__}"
                print(f"  ! {site}: {notu}")
            kaynak_sonuclari.append((site, bulunan, notu))
            if ulke_kodu:
                for ad, link, logo in bulunan:
                    eklenecek.append({
                        "ad": ad, "url": link, "ulke_kodu": ulke_kodu, "ulke": ulke_kodu,
                        "bolge": "", "dil": "", "etiketler": "", "codec": "?", "bitrate": 0,
                        "web_sitesi": "", "logo": logo, "id": f"kaynak-{site}",
                        "_adaylar": [link], "_elle_il": "", "_hls": False,
                    })
        if eklenecek:
            liste = birlestir(liste, eklenecek)

    # MP3/AAC ve m3u8 listelerini ayır. Aynı radyonun MP3/AAC'si varsa m3u8'ini alma.
    hls_liste = [k for k in liste if k.get("_hls")]
    liste = [k for k in liste if not k.get("_hls")]
    once = len(liste) + len(hls_liste)
    liste = tekillestir(liste)
    hls_liste = tekillestir(hls_liste)
    if not a.logo_arama_yok:
        logo_bul.logolari_tamamla(liste + hls_liste, os.path.join(a.cikti, "data", "logo_onbellek.json"))
    var_olan = {(k["ulke_kodu"], ad_anahtari(k["ad"])) for k in liste}
    hls_liste = [k for k in hls_liste if (k["ulke_kodu"], ad_anahtari(k["ad"])) not in var_olan]
    print(f"  Kopyalar birleştirildi: {once} -> {len(liste) + len(hls_liste)}")
    print(f"  MP3/AAC: {len(liste)} · m3u8 (ayrı liste): {len(hls_liste)}")

    if not liste:
        print("! Hiç istasyon bulunamadı, dosyalar değiştirilmedi.")
        sys.exit(1)

    ulke_sayisi = ciktilari_yaz(liste, a.cikti, a.txt_bicim, a.m3u, elenenler, kaynak_sonuclari, hls_liste)
    print(f"✓ Bitti: {len(liste)} istasyon, {ulke_sayisi} ülke yazıldı.")


if __name__ == "__main__":
    main()
