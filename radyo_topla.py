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
        if sayi(h.get("hls")) == 1:
            ele("HLS (m3u8) yayın")
            continue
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
            "_adaylar": adaylar,
            "_rb_bozuk": rb_bozuk,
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
    except urllib.error.HTTPError as hata:
        if hata.code in (404, 410):
            return "ret", f"link silinmiş (HTTP {hata.code})"
        return "belirsiz", f"HTTP {hata.code}"
    except urllib.error.URLError as hata:
        # Sunucu adı hiç bulunamıyorsa (DNS) link kesin ölüdür; yurt dışı engeli böyle görünmez
        if isinstance(hata.reason, socket.gaierror):
            return "ret", "sunucu bulunamadı (adres artık yok)"
        return "belirsiz", type(hata.reason).__name__
    except socket.gaierror:
        return "ret", "sunucu bulunamadı (adres artık yok)"
    except Exception as hata:
        return "belirsiz", type(hata).__name__


def kontrol_et(liste, is_parcacigi=64):
    """Her istasyonun adreslerini dener. Dönüş: (kalanlar, elenenler)"""
    print(f"> {len(liste)} yayın tek tek kontrol ediliyor (biraz sürebilir)...")

    def dene(k):
        ilk_sonuc = None
        for u in k["_adaylar"]:
            durum, aciklama = yayin_kontrol(u)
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
            eski.update(ad=e["ad"], _elle_il=e["_elle_il"])
        else:
            sozluk[anahtar] = e
    sonuc = list(sozluk.values())
    sonuc.sort(key=lambda k: (k["ulke_kodu"], dogal_sira(k["ad"]), k["url"]))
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


def ciktilari_yaz(liste, klasor, txt_bicim="ad-link", m3u_de=False, elenenler=(), kaynak_sonuclari=()):
    ulke_klasoru = os.path.join(klasor, "ulkeler")
    il_klasoru = os.path.join(klasor, "turkiye_iller")
    veri = os.path.join(klasor, "data")
    pl = os.path.join(klasor, "playlists")
    # Eski ülke dosyalarını temizle (istasyonu kalmayan ülkenin dosyası kalmasın)
    shutil.rmtree(ulke_klasoru, ignore_errors=True)
    shutil.rmtree(pl, ignore_errors=True)
    shutil.rmtree(il_klasoru, ignore_errors=True)
    kaynak_klasoru = os.path.join(klasor, "kaynaklar")
    shutil.rmtree(kaynak_klasoru, ignore_errors=True)
    os.makedirs(ulke_klasoru, exist_ok=True)
    os.makedirs(veri, exist_ok=True)

    # Türk radyolarının ilini bul
    for k in liste:
        k.pop("_adaylar", None)
        k.pop("_rb_bozuk", None)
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
    ulke_adlari = {
        kod: Counter(k["ulke"] for k in ist).most_common(1)[0][0]
        for kod, ist in gruplar.items()
    }
    # Tüm kayıtlarda ülke adını tekleştir
    for k in liste:
        k["ulke"] = ulke_adlari[k["ulke_kodu"]]

    # Ülke sırası: ülke adına göre alfabetik
    sira = sorted(gruplar, key=lambda c: (ulke_adlari[c].casefold(), c))

    # 1) Her ülke kendi klasöründe:  ulkeler/TR_Turkiye/TR_Turkiye.txt
    dosyalar = {}
    for kod in sira:
        ad = dosya_adi(kod, ulke_adlari[kod])
        dosyalar[kod] = f"ulkeler/{ad}/{ad}.txt"
        os.makedirs(os.path.join(ulke_klasoru, ad), exist_ok=True)
        txt_yaz(os.path.join(klasor, dosyalar[kod]),
                [txt_satiri(k, txt_bicim) for k in gruplar[kod]])

    # 1b) Türkiye il il:  turkiye_iller/34_Istanbul.txt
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
    if il_gruplari:
        os.makedirs(il_klasoru, exist_ok=True)
        for dosya, istasyonlar in il_gruplari.items():
            txt_yaz(os.path.join(il_klasoru, f"{dosya}.txt"),
                    [txt_satiri(k, txt_bicim) for k in istasyonlar])
    for k in liste:
        k.pop("_il", None)

    # 2) Tüm ülkeler tek TXT:  tum_ulkeler.txt
    tum = []
    for kod in sira:
        tum.extend(txt_satiri(k, txt_bicim, ulke_dahil=True) for k in gruplar[kod])
    txt_yaz(os.path.join(klasor, "tum_ulkeler.txt"), tum)

    # 3) İsteğe bağlı M3U (--m3u)
    if m3u_de:
        os.makedirs(os.path.join(pl, "ulkeler"), exist_ok=True)
        m3u_yaz(os.path.join(pl, "tum_ulkeler.m3u"), [k for c in sira for k in gruplar[c]])
        for kod in sira:
            m3u_yaz(os.path.join(pl, "ulkeler", f"{dosya_adi(kod, ulke_adlari[kod])}.m3u"), gruplar[kod])
        if il_gruplari:
            os.makedirs(os.path.join(pl, "turkiye_iller"), exist_ok=True)
            for dosya, istasyonlar in il_gruplari.items():
                m3u_yaz(os.path.join(pl, "turkiye_iller", f"{dosya}.m3u"), istasyonlar)

    # 4) Ham veri
    with open(os.path.join(veri, "radyolar.json"), "w", encoding="utf-8") as f:
        json.dump(liste, f, ensure_ascii=False, separators=(",", ":"))
    with open(os.path.join(veri, "radyolar.csv"), "w", encoding="utf-8-sig", newline="") as f:
        alanlar = list(liste[0].keys()) if liste else ["ad", "url"]
        yazici = csv.DictWriter(f, fieldnames=alanlar)
        yazici.writeheader()
        yazici.writerows(liste)

    # 4b) Kaynak sitelerden bulunanlar:  kaynaklar/site.com.txt  +  kaynaklar/_DURUM.txt
    if kaynak_sonuclari:
        os.makedirs(kaynak_klasoru, exist_ok=True)
        durum = []
        for site, bulunan, notu in kaynak_sonuclari:
            if bulunan:
                txt_yaz(os.path.join(kaynak_klasoru, re.sub(r"[^A-Za-z0-9._-]+", "_", site) + ".txt"),
                        [f"{ad.replace('|', '/')} | {link}" for ad, link in bulunan])
            durum.append(f"{site} | {len(bulunan)} yayın" + (f" | {notu}" if notu else ""))
        txt_yaz(os.path.join(kaynak_klasoru, "_DURUM.txt"), durum)

    # 5) Elenenler raporu: hangi radyo neden listeye girmedi
    elenenler = sorted(elenenler, key=lambda e: (e["ulke"].casefold(), dogal_sira(e["ad"])))
    txt_yaz(os.path.join(veri, "elenenler.txt"),
            [" | ".join([e["ulke"], e["ad"].replace("|", "/"), e["sebep"], e["url"]]) for e in elenenler])

    # 6) LISTE.md — ülke tablosu ve linkler
    satirlar = [
        "# Dünya Radyoları — Ülke Listesi",
        "",
        f"Toplam **{len(liste)}** istasyon, **{len(gruplar)}** ülke. "
        "Tüm linkler doğrudan MP3/AAC yayındır.",
        "",
        f"Tüm ülkeler tek dosyada: [tum_ulkeler.txt]({raw_link('tum_ulkeler.txt') or 'tum_ulkeler.txt'})",
        "",
        "| Kod | Ülke | İstasyon | Dosya |",
        "|---|---|---:|---|",
    ]
    for kod in sira:
        yol = dosyalar[kod]
        link = raw_link(yol) or yol
        satirlar.append(f"| {kod} | {ulke_adlari[kod]} | {len(gruplar[kod])} | "
                        f"[{os.path.basename(yol)}]({link}) |")
    if il_gruplari:
        ozel = {turkiye_iller.ULUSAL_DOSYA, turkiye_iller.BELIRSIZ_DOSYA}
        satirlar += ["", "## Türkiye — Ulusal ve İl İl", "",
                     f"Ulusal: **{len(il_gruplari.get(turkiye_iller.ULUSAL_DOSYA, []))}** radyo · "
                     f"İllere ayrılan: **{sum(len(v) for d, v in il_gruplari.items() if d not in ozel)}** radyo, "
                     f"**{len([d for d in il_gruplari if d not in ozel])}** il · "
                     f"İli belirsiz: **{len(il_gruplari.get(turkiye_iller.BELIRSIZ_DOSYA, []))}** radyo", "",
                     "| İl | İstasyon | Dosya |", "|---|---:|---|"]
        for dosya in sorted(il_gruplari):
            yol = f"turkiye_iller/{dosya}.txt"
            satirlar.append(f"| {il_gosterim[dosya]} | {len(il_gruplari[dosya])} | "
                            f"[{dosya}.txt]({raw_link(yol) or yol}) |")
    with open(os.path.join(klasor, "LISTE.md"), "w", encoding="utf-8", newline="\n") as f:
        f.write("\n".join(satirlar) + "\n")

    return len(gruplar)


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
            site = urllib.parse.urlparse(site_url).netloc.replace("www.", "") or site_url
            try:
                bulunan, notu = kaynak_siteler.site_tara(site_url, yayin_kontrol)
            except Exception as hata:
                bulunan, notu = [], f"taranamadı: {type(hata).__name__}"
                print(f"  ! {site}: {notu}")
            kaynak_sonuclari.append((site, bulunan, notu))
            if ulke_kodu:
                for ad, link in bulunan:
                    eklenecek.append({
                        "ad": ad, "url": link, "ulke_kodu": ulke_kodu, "ulke": ulke_kodu,
                        "bolge": "", "dil": "", "etiketler": "", "codec": "?", "bitrate": 0,
                        "web_sitesi": site_url, "logo": "", "id": f"kaynak-{site}",
                        "_adaylar": [link], "_elle_il": "",
                    })
        if eklenecek:
            liste = birlestir(liste, eklenecek)

    if not liste:
        print("! Hiç istasyon bulunamadı, dosyalar değiştirilmedi.")
        sys.exit(1)

    ulke_sayisi = ciktilari_yaz(liste, a.cikti, a.txt_bicim, a.m3u, elenenler, kaynak_sonuclari)
    print(f"✓ Bitti: {len(liste)} istasyon, {ulke_sayisi} ülke yazıldı.")


if __name__ == "__main__":
    main()
