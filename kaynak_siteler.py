"""
kaynaklar.txt'deki web sitelerini tarar, sayfalarda geçen DOĞRUDAN MP3/AAC
yayın linklerini bulur.

- Sitenin robots.txt kurallarına uyulur. Bot girişini yasaklayan site atlanır
  (sebebi kayıtlara yazılır).
- Verilen sayfa ve aynı sitedeki iç sayfalar (en fazla SAYFA_SINIRI kadar) okunur.
- Bulunan her link tek tek denenir. Sadece gerçekten MP3/AAC ses verenler alınır.
- Sonuçlar kaynaklar/<site>.txt dosyasına yazılır. Satırda ülke kodu verildiyse
  o ülkenin listesine (Türkiye ise il/ulusal dosyalarına) da eklenir.

Not: Radyoların yayın linkini sayfa açılınca JavaScript ile yükleyen ya da
uygulama üzerinden veren siteler taranamaz; bu sitelerde 0 sonuç çıkar.
"""

import html
import re
import time
import urllib.parse
import urllib.request
import urllib.robotparser
from concurrent.futures import ThreadPoolExecutor

SAYFA_SINIRI = 300        # site başına en fazla okunacak sayfa
BEKLEME = 0.3             # sayfa istekleri arası bekleme (siteyi yormamak için)
USER_AGENT = "DunyaRadyolari/1.0 (+https://github.com/arapturk/WORLD-RADIO-BY-GREEN)"

_LINK = re.compile(r"""https?://[^\s"'<>\\)]+""", re.I)
_HREF = re.compile(r"""href\s*=\s*["']([^"'#]+)["']""", re.I)
_BASLIK = re.compile(r"<title[^>]*>(.*?)</title>", re.I | re.S)
_OG_BASLIK = re.compile(r"""<meta[^>]+property=["']og:title["'][^>]+content=["']([^"']+)""", re.I)

# Yayın linkine benzeyen adresler
_YAYIN_IPUCU = re.compile(
    r"(\.mp3|\.aac|\.aacp|/stream|;stream|/live|/listen|icecast|shoutcast|/radio\b|:\d{4,5}/?$|:\d{4,5}/;)",
    re.I)
_ATLA = re.compile(r"\.(m3u8?|pls|asx|xspf|jpg|jpeg|png|gif|svg|webp|css|js|json|xml|ico|pdf|zip|apk|mp4)(\?|$)", re.I)


def kaynaklari_oku(yol):
    """
    kaynaklar.txt satırları:
        https://site.com
        https://site.com | TR      (bulunanlar Türkiye listesine de eklensin)
    """
    import os
    if not os.path.exists(yol):
        return []
    kaynaklar = []
    with open(yol, encoding="utf-8-sig") as f:
        for satir in f:
            satir = satir.strip()
            if not satir or satir.startswith("#"):
                continue
            parca = [p.strip() for p in satir.split("|")]
            url = parca[0]
            if not url.lower().startswith(("http://", "https://")):
                url = "https://" + url
            ulke = parca[1].upper()[:2] if len(parca) > 1 and parca[1] else ""
            kaynaklar.append((url, ulke))
    return kaynaklar


def _getir(url, timeout=20):
    req = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as y:
        tur = (y.headers.get("Content-Type") or "").lower()
        if "html" not in tur and "text" not in tur:
            return None
        return y.read(2_000_000).decode("utf-8", "replace")


def _baslik(sayfa, site_adi):
    m = _OG_BASLIK.search(sayfa) or _BASLIK.search(sayfa)
    if not m:
        return ""
    b = " ".join(html.unescape(m.group(1)).split())
    # "Radyo Adı - Canlı Dinle | site.com" -> "Radyo Adı"
    b = re.split(r"\s[\|\-–—:]\s", b)[0]
    b = re.sub(r"\b(canl[ıi] dinle|dinle|online|listen live|listen|live)\b", "", b, flags=re.I).strip(" -|")
    return "" if b.lower() in (site_adi.lower(), site_adi.split(".")[0].lower()) else b


def site_tara(baslangic, kontrol_fonksiyonu, kayit=print):
    """
    Bir siteyi tarar. Dönüş: [(radyo_adı, yayın_linki), ...]
    kontrol_fonksiyonu(url) -> ("ok"|"ret"|"belirsiz", açıklama)
    """
    p = urllib.parse.urlparse(baslangic)
    kok = f"{p.scheme}://{p.netloc}"
    site_adi = p.netloc.replace("www.", "")

    robot = urllib.robotparser.RobotFileParser()
    robot.set_url(kok + "/robots.txt")
    try:
        robot.read()
    except Exception:
        robot = None  # robots.txt okunamadıysa kısıtlama yok sayılır
    if robot and not robot.can_fetch(USER_AGENT, baslangic):
        kayit(f"  ! {site_adi}: site bot girişini yasaklıyor (robots.txt), atlandı")
        return [], "site bot girişini yasaklıyor (robots.txt)"

    sira, gorulen, adaylar = [baslangic], {baslangic}, {}
    okunan = acilan = 0
    while sira and okunan < SAYFA_SINIRI:
        url = sira.pop(0)
        if robot and not robot.can_fetch(USER_AGENT, url):
            continue
        try:
            sayfa = _getir(url)
        except Exception:
            sayfa = None
        okunan += 1
        time.sleep(BEKLEME)
        if not sayfa:
            continue
        acilan += 1
        ad = _baslik(sayfa, site_adi)

        for ham in _LINK.findall(html.unescape(sayfa)):
            link = ham.rstrip(".,;)'\"")
            if _ATLA.search(link) or not _YAYIN_IPUCU.search(link):
                continue
            if urllib.parse.urlparse(link).netloc == p.netloc and not re.search(r"\.(mp3|aacp?)\b|stream", link, re.I):
                continue  # sitenin kendi sayfası, yayın değil
            adaylar.setdefault(link, ad)

        for h in _HREF.findall(sayfa):
            tam = urllib.parse.urljoin(url, html.unescape(h)).split("#")[0]
            hp = urllib.parse.urlparse(tam)
            if hp.netloc == p.netloc and tam not in gorulen and not _ATLA.search(tam):
                gorulen.add(tam)
                sira.append(tam)

    kayit(f"  {site_adi}: {okunan} sayfa okundu, {len(adaylar)} olası yayın linki bulundu, test ediliyor...")
    if not acilan:
        return [], "site açılamadı (adres yanlış ya da site erişimi engelliyor)"
    if not adaylar:
        return [], "sayfalarda doğrudan yayın linki yok (link JavaScript/uygulama ile yükleniyor olabilir)"

    linkler = list(adaylar)
    with ThreadPoolExecutor(max_workers=32) as havuz:
        sonuclar = list(havuz.map(kontrol_fonksiyonu, linkler))

    bulunan, sayac = [], {}
    for link, (durum, _) in zip(linkler, sonuclar):
        if durum != "ok":  # kaynak sitelerden sadece kesin çalışan MP3/AAC alınır
            continue
        ad = adaylar[link] or urllib.parse.urlparse(link).netloc
        sayac[ad] = sayac.get(ad, 0) + 1
        bulunan.append((ad if sayac[ad] == 1 else f"{ad} ({sayac[ad]})", link))
    kayit(f"  {site_adi}: {len(bulunan)} çalışan MP3/AAC yayın alındı")
    return bulunan, ""
