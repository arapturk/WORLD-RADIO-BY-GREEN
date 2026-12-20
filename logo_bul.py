"""
Logosu olmayan radyoların logosunu kendi web sitelerinden bulur.

Sitedeki şu etiketlere bakılır (en iyisi seçilir):
  1) apple-touch-icon        (kare, genelde 180x180)
  2) icon (boyutu 96px ve üstü)
  3) og:image                (paylaşım görseli)
  4) icon (daha küçük)

Bulunanlar data/logo_onbellek.json dosyasında saklanır; her gün sadece yeni
siteler taranır. Böylece zamanla neredeyse tüm radyoların logosu dolar.
"""

import html
import json
import os
import re
import time
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor, as_completed

USER_AGENT = "Mozilla/5.0 (Linux; Android 14) GreenRadyo/1.0"
GUN = 86400

_LINK = re.compile(r"<link\b[^>]*>", re.I)
_META = re.compile(r"<meta\b[^>]*>", re.I)
_ATTR = re.compile(r"""([a-zA-Z:_-]+)\s*=\s*("([^"]*)"|'([^']*)'|([^\s>]+))""")


def _ozellikler(etiket):
    return {m.group(1).lower(): html.unescape(m.group(3) or m.group(4) or m.group(5) or "")
            for m in _ATTR.finditer(etiket)}


def _boyut(sizes):
    m = re.search(r"(\d+)\s*x\s*(\d+)", sizes or "")
    return int(m.group(1)) if m else 0


def _uygun(url):
    u = url.lower().split("?")[0]
    return url.startswith(("http://", "https://")) and not u.endswith((".svg", ".ico")) and "data:" not in u


def sayfadan_logo(sayfa, taban):
    """HTML'den en uygun logo adresini seçer."""
    adaylar = []  # (öncelik, boyut, url)
    for etiket in _LINK.findall(sayfa):
        o = _ozellikler(etiket)
        rel = o.get("rel", "").lower()
        href = o.get("href", "")
        if not href:
            continue
        url = urllib.parse.urljoin(taban, href)
        if "apple-touch-icon" in rel:
            adaylar.append((4, _boyut(o.get("sizes")) or 180, url))
        elif "icon" in rel:
            b = _boyut(o.get("sizes"))
            adaylar.append((3 if b >= 96 else 1, b, url))
    for etiket in _META.findall(sayfa):
        o = _ozellikler(etiket)
        ad = (o.get("property") or o.get("name") or o.get("itemprop") or "").lower()
        if ad in ("og:image", "og:image:url", "twitter:image", "image") and o.get("content"):
            adaylar.append((2, 0, urllib.parse.urljoin(taban, o["content"])))
    adaylar = [a for a in adaylar if _uygun(a[2])]
    if not adaylar:
        return ""
    adaylar.sort(key=lambda a: (a[0], a[1]), reverse=True)
    return adaylar[0][2]


def siteden_logo(site, timeout=8):
    try:
        req = urllib.request.Request(site, headers={"User-Agent": USER_AGENT, "Accept": "text/html"})
        with urllib.request.urlopen(req, timeout=timeout) as y:
            if "html" not in (y.headers.get("Content-Type") or "").lower():
                return ""
            sayfa = y.read(400_000).decode("utf-8", "replace")
            return sayfadan_logo(sayfa, y.geturl())
    except Exception:
        return ""


def _site_anahtari(url):
    p = urllib.parse.urlparse(url.strip())
    if p.scheme not in ("http", "https") or not p.netloc:
        return ""
    return f"{p.scheme}://{p.netloc}{p.path or '/'}"


def logolari_tamamla(istasyonlar, onbellek_yolu, sure_siniri=900, is_parcacigi=32, kayit=print):
    """Logosu boş olan istasyonların logosunu web sitelerinden bulup doldurur."""
    try:
        with open(onbellek_yolu, encoding="utf-8") as f:
            onbellek = json.load(f)
    except Exception:
        onbellek = {}

    simdi = time.time()
    eksik = [k for k in istasyonlar if not k.get("logo") and _site_anahtari(k.get("web_sitesi", ""))]
    siteler = {_site_anahtari(k["web_sitesi"]) for k in eksik}

    def taranmali(site):
        kayitli = onbellek.get(site)
        if not kayitli:
            return True
        yas = simdi - kayitli.get("t", 0)
        # bulunanları 30 günde, bulunamayanları 7 günde bir yeniden dene
        return yas > (30 * GUN if kayitli.get("logo") else 7 * GUN)

    taranacak = [s for s in siteler if taranmali(s)]
    kayit(f"> Logo aranıyor: {len(eksik)} radyonun logosu yok, {len(taranacak)} site taranacak")

    baslangic = time.time()
    bulunan = 0
    with ThreadPoolExecutor(max_workers=is_parcacigi) as havuz:
        isler = {}
        for site in taranacak:
            isler[havuz.submit(siteden_logo, site)] = site
        for is_ in as_completed(isler):
            site = isler[is_]
            try:
                logo = is_.result()
            except Exception:
                logo = ""
            onbellek[site] = {"logo": logo, "t": int(simdi)}
            bulunan += bool(logo)
            if time.time() - baslangic > sure_siniri:
                kayit("  (süre doldu, kalan siteler yarın taranacak)")
                for diger in isler:
                    diger.cancel()
                break

    dolan = 0
    for k in eksik:
        logo = onbellek.get(_site_anahtari(k["web_sitesi"]), {}).get("logo", "")
        if logo:
            k["logo"] = logo
            dolan += 1
    kayit(f"  {bulunan} sitede yeni logo bulundu, {dolan} radyonun logosu dolduruldu")

    # Hâlâ logosu yoksa: sitenin simgesi (Google'ın simge servisi; küçük/eksikse uygulama harf logosu koyar)
    sosyal = ("facebook.", "instagram.", "youtube.", "twitter.", "x.com", "tiktok.", "wordpress.com",
              "blogspot.", "radio-browser", "radiobrowser", "shoutcast", "icecast", "zeno.fm", "tunein.",
              "google.", "linktr.ee", "bit.ly", "spotify.")
    simge = 0
    for k in istasyonlar:
        if k.get("logo"):
            continue
        host = urllib.parse.urlparse((k.get("web_sitesi") or "").strip()).netloc.lower()
        if not host or any(x in host for x in sosyal):
            continue
        k["logo"] = "https://www.google.com/s2/favicons?sz=256&domain=" + host
        simge += 1
    kayit(f"  {simge} radyoya site simgesi eklendi")

    os.makedirs(os.path.dirname(onbellek_yolu), exist_ok=True)
    with open(onbellek_yolu, "w", encoding="utf-8") as f:
        json.dump(onbellek, f, ensure_ascii=False, separators=(",", ":"), sort_keys=True)
