#!/usr/bin/env python3
"""
Dünya radyolarının yayın (stream) linklerini toplar.

Kaynak: Radio Browser (https://www.radio-browser.info) — açık, ücretsiz,
topluluk tarafından tutulan radyo veritabanı. API anahtarı gerekmez.

Üretilen dosyalar:
  ulkeler/TR_Turkiye.txt            -> her ülke için ayrı TXT (Radyo Adı | link)
  tum_ulkeler.txt                   -> tüm ülkeler tek TXT (Ülke | Radyo Adı | link)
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
import sys
import time
import unicodedata
import urllib.parse
import urllib.request
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor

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
                       {"hidebroken": "true"})
            print(f"  {kod}: {len(veri)} istasyon")
            hepsi.extend(veri)
        return hepsi

    offset = 0
    while True:
        sayfa = api(sunucular, "/json/stations", {
            "hidebroken": "true",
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


def duzenle(ham_liste, min_bitrate=0, bozuklari_dahil_et=False, kodekler=None):
    """Kayıtları sadeleştirir; bozukları, m3u/HLS linklerini ve tekrarları ayıklar."""
    kodekler = kodekler or set(VARSAYILAN_KODEKLER.split(","))
    en_iyi = {}  # url -> (oy, kayıt)
    for h in ham_liste:
        if not bozuklari_dahil_et and sayi(h.get("lastcheckok")) != 1:
            continue
        if sayi(h.get("hls")) == 1:  # HLS (m3u8 parça parça) yayın: alma
            continue
        codec = kodek_adi(h.get("codec"))
        if codec not in kodekler:  # sadece MP3 / AAC (bilinmeyenler de alınmaz)
            continue
        url = temiz_metin(h.get("url_resolved") or h.get("url"))
        if not url.lower().startswith(("http://", "https://")):
            continue
        if liste_linki_mi(url):
            continue
        ad = temiz_metin(h.get("name"))
        if not ad:
            continue
        bitrate = sayi(h.get("bitrate"))
        if min_bitrate and bitrate and bitrate < min_bitrate:
            continue

        kayit = {
            "ad": ad,
            "url": url,
            "ulke_kodu": (temiz_metin(h.get("countrycode")).upper() or "XX")[:2],
            "ulke": temiz_metin(h.get("country")) or "Bilinmeyen",
            "bolge": temiz_metin(h.get("state")),
            "dil": temiz_metin(h.get("language")),
            "etiketler": temiz_metin(h.get("tags")),
            "codec": codec,
            "bitrate": bitrate,
            "web_sitesi": temiz_metin(h.get("homepage")),
            "logo": temiz_metin(h.get("favicon")),
            "id": temiz_metin(h.get("stationuuid")),
        }
        anahtar = url.lower().rstrip("/")
        oy = sayi(h.get("votes"))
        if anahtar not in en_iyi or oy > en_iyi[anahtar][0]:
            en_iyi[anahtar] = (oy, kayit)

    liste = [k for _, k in en_iyi.values()]
    liste.sort(key=lambda k: (k["ulke_kodu"], dogal_sira(k["ad"]), k["url"]))
    return liste


# ------------------------------------------------- İsteğe bağlı kontrol -----

def yayin_kontrol(url, timeout=8):
    """
    Yayına bağlanır. Dönüş: (çalışıyor_mu, son_url)
    - Yönlendirme sonrası adres .m3u/.m3u8/.pls olursa reddeder
    - Sunucu Content-Type olarak MP3/AAC ses bildirmiyorsa reddeder
      (playlist, HLS, HTML hata sayfası vb. elenir)
    - Gerçekten ses verisi geldiğini görmek için birkaç KB okur
    """
    try:
        req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT, "Icy-MetaData": "0"})
        with urllib.request.urlopen(req, timeout=timeout) as yanit:
            son_url = yanit.geturl()
            if yanit.status >= 400 or liste_linki_mi(son_url):
                return False, url
            tur = (yanit.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if not tur.startswith(MP3_TURLERI + AAC_TURLERI):
                return False, url
            veri = yanit.read(4096)
            if len(veri) < 1024 or veri.lstrip().startswith((b"#EXTM3U", b"[playlist]", b"<")):
                return False, url
            return True, son_url
    except http.client.BadStatusLine as hata:
        # Eski SHOUTcast sunucuları "ICY 200 OK" döner; bunlar doğrudan MP3/AAC yayındır
        return "ICY" in str(hata), url
    except Exception:
        return False, url


def kontrol_et(liste, is_parcacigi=64):
    print(f"> {len(liste)} yayın tek tek kontrol ediliyor (biraz sürebilir)...")
    with ThreadPoolExecutor(max_workers=is_parcacigi) as havuz:
        sonuclar = list(havuz.map(lambda k: yayin_kontrol(k["url"]), liste))
    calisan = []
    for k, (ok, son_url) in zip(liste, sonuclar):
        if ok:
            k["url"] = son_url  # yönlendirme varsa son (doğrudan) adresi yaz
            calisan.append(k)
    print(f"  {len(calisan)} çalışıyor, {len(liste) - len(calisan)} elendi")
    return calisan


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


def ciktilari_yaz(liste, klasor, txt_bicim="ad-link", m3u_de=False):
    ulke_klasoru = os.path.join(klasor, "ulkeler")
    veri = os.path.join(klasor, "data")
    pl = os.path.join(klasor, "playlists")
    # Eski ülke dosyalarını temizle (istasyonu kalmayan ülkenin dosyası kalmasın)
    shutil.rmtree(ulke_klasoru, ignore_errors=True)
    shutil.rmtree(pl, ignore_errors=True)
    os.makedirs(ulke_klasoru, exist_ok=True)
    os.makedirs(veri, exist_ok=True)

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

    # 1) Her ülke için ayrı TXT:  ulkeler/TR_Turkiye.txt
    dosyalar = {}
    for kod in sira:
        ad = dosya_adi(kod, ulke_adlari[kod])
        dosyalar[kod] = f"ulkeler/{ad}.txt"
        txt_yaz(os.path.join(klasor, dosyalar[kod]),
                [txt_satiri(k, txt_bicim) for k in gruplar[kod]])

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

    # 4) Ham veri
    with open(os.path.join(veri, "radyolar.json"), "w", encoding="utf-8") as f:
        json.dump(liste, f, ensure_ascii=False, separators=(",", ":"))
    with open(os.path.join(veri, "radyolar.csv"), "w", encoding="utf-8-sig", newline="") as f:
        alanlar = list(liste[0].keys()) if liste else ["ad", "url"]
        yazici = csv.DictWriter(f, fieldnames=alanlar)
        yazici.writeheader()
        yazici.writerows(liste)

    # 5) LISTE.md — ülke tablosu ve linkler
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
    liste = duzenle(ham, a.min_bitrate, a.bozuklar_dahil, kodekler)
    print(f"  Temizlenmiş (sadece {', '.join(sorted(kodekler))}, m3u/HLS yok, tekrarsız): {len(liste)}")

    if a.kontrol:
        liste = kontrol_et(liste)
        # yönlendirmeyle aynı adrese düşenleri tekrar ayıkla
        goruldu, tekil = set(), []
        for k in liste:
            anahtar = k["url"].lower().rstrip("/")
            if anahtar not in goruldu:
                goruldu.add(anahtar)
                tekil.append(k)
        liste = tekil

    if not liste:
        print("! Hiç istasyon bulunamadı, dosyalar değiştirilmedi.")
        sys.exit(1)

    ulke_sayisi = ciktilari_yaz(liste, a.cikti, a.txt_bicim, a.m3u)
    print(f"✓ Bitti: {len(liste)} istasyon, {ulke_sayisi} ülke yazıldı.")


if __name__ == "__main__":
    main()
