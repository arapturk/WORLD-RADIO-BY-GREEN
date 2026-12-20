"""
Türk radyolarının hangi ile ait olduğunu bulur.

Sıra:
  0) Ulusal radyolar (TRT, Joy, Kral, Power, Number1, Süper FM...) ayrı grup: "00_Ulusal"
  1) ekstra_radyolar.txt'de elle yazılan il (ya da "Ulusal")
  2) Radio Browser'daki "state" (il) bilgisi
  3) Radyo adında geçen il / ilçe / üniversite adı  (ör. "Bodrum FM" -> Muğla)
  4) Radyo adındaki plaka kodu  (ör. "Radyo 44" -> Malatya)
  5) Etiketlerde geçen il adı
Bulunamazsa: "99_Il_Belirsiz" (internet radyoları ve ili anlaşılamayan yerel radyolar).
"""

import re
import unicodedata

# (plaka, il adı, [radyo adında geçebilecek diğer adlar: ilçe, eski ad, üniversite...])
ILLER = [
    (1, "Adana", ["seyhan", "ceyhan", "kozan", "incirlik", "cukurova"]),
    (2, "Adıyaman", []),
    (3, "Afyonkarahisar", ["afyon"]),
    (4, "Ağrı", ["dogubayazit", "patnos", "tutak"]),
    (5, "Amasya", ["merzifon"]),
    (6, "Ankara", ["odtu", "bilkent", "tedu", "ilef", "polatli", "beypazari"]),
    (7, "Antalya", ["alanya", "manavgat", "side", "kemer", "kas", "serik", "akdeniz universitesi"]),
    (8, "Artvin", ["hopa"]),
    (9, "Aydın", ["kusadasi", "didim", "nazilli", "soke"]),
    (10, "Balıkesir", ["edremit", "bandirma", "ayvalik", "gonen"]),
    (11, "Bilecik", []),
    (12, "Bingöl", []),
    (13, "Bitlis", ["tatvan", "ahlat"]),
    (14, "Bolu", ["goynuk"]),
    (15, "Burdur", []),
    (16, "Bursa", ["inegol", "gemlik", "mudanya", "uludag"]),
    (17, "Çanakkale", ["bozcaada", "gokceada", "biga", "gelibolu"]),
    (18, "Çankırı", []),
    (19, "Çorum", []),
    (20, "Denizli", ["pamukkale"]),
    (21, "Diyarbakır", ["amed"]),
    (22, "Edirne", ["kesan"]),
    (23, "Elazığ", ["karakocan", "harput"]),
    (24, "Erzincan", []),
    (25, "Erzurum", ["dadas"]),
    (26, "Eskişehir", ["estu", "anadolu universitesi", "radyo a"]),
    (27, "Gaziantep", ["antep", "hku"]),
    (28, "Giresun", ["espiye"]),
    (29, "Gümüşhane", ["siran"]),
    (30, "Hakkari", ["yuksekova"]),
    (31, "Hatay", ["antakya", "iskenderun"]),
    (32, "Isparta", []),
    (33, "Mersin", ["icel", "tarsus", "silifke", "erdemli"]),
    (34, "İstanbul", ["istanbul", "sile", "esenler", "basaksehir", "kadikoy", "besiktas", "uskudar"]),
    (35, "İzmir", ["cesme", "karsiyaka", "bornova", "bergama"]),
    (36, "Kars", ["sarikamis"]),
    (37, "Kastamonu", []),
    (38, "Kayseri", []),
    (39, "Kırklareli", ["luleburgaz"]),
    (40, "Kırşehir", []),
    (41, "Kocaeli", ["izmit", "gebze"]),
    (42, "Konya", ["seydisehir", "aksehir"]),
    (43, "Kütahya", []),
    (44, "Malatya", []),
    (45, "Manisa", ["soma", "akhisar", "salihli"]),
    (46, "Kahramanmaraş", ["maras"]),
    (47, "Mardin", ["kiziltepe", "midyat"]),
    (48, "Muğla", ["bodrum", "marmaris", "fethiye", "dalaman", "milas"]),
    (49, "Muş", []),
    (50, "Nevşehir", ["kapadokya", "urgup"]),
    (51, "Niğde", []),
    (52, "Ordu", ["unye", "fatsa"]),
    (53, "Rize", []),
    (54, "Sakarya", ["adapazari"]),
    (55, "Samsun", ["omu", "bafra", "carsamba"]),
    (56, "Siirt", []),
    (57, "Sinop", []),
    (58, "Sivas", []),
    (59, "Tekirdağ", ["corlu", "cerkezkoy"]),
    (60, "Tokat", ["zile", "turhal", "erbaa"]),
    (61, "Trabzon", ["ktu", "akcaabat", "of"]),
    (62, "Tunceli", ["dersim"]),
    (63, "Şanlıurfa", ["urfa", "siverek"]),
    (64, "Uşak", []),
    (65, "Van", ["gevas", "ercis"]),
    (66, "Yozgat", ["bogazliyan", "sorgun"]),
    (67, "Zonguldak", ["devrek"]),
    (68, "Aksaray", []),
    (69, "Bayburt", []),
    (70, "Karaman", []),
    (71, "Kırıkkale", []),
    (72, "Batman", []),
    (73, "Şırnak", ["cizre"]),
    (74, "Bartın", []),
    (75, "Ardahan", []),
    (76, "Iğdır", []),
    (77, "Yalova", []),
    (78, "Karabük", ["safranbolu"]),
    (79, "Kilis", []),
    (80, "Osmaniye", []),
    (81, "Düzce", []),
]

# Tek başına başka anlama gelebilen kısa kelimeler: sadece Radio Browser'ın il
# bilgisinde ya da elle yazılınca kullanılır, radyo adından tahmin edilmez.
ADDAN_TAHMIN_EDILMEZ = {"side", "kas", "of", "ordu", "radyo a", "amed"}

_TR = str.maketrans("çğıİöşüÇĞÖŞÜâîûÂÎÛ", "cgiiosuCGOSUaiuAIU")


def sadelestir(metin):
    """'İSTANBUL', 'Istanbul Province', 'Muğla' -> 'istanbul', 'istanbul province', 'mugla'"""
    m = (metin or "").translate(_TR)
    m = unicodedata.normalize("NFKD", m).encode("ascii", "ignore").decode("ascii").lower()
    return re.sub(r"[^a-z0-9]+", " ", m).strip()


# sadeleştirilmiş ad -> (plaka, il)
_TAM_AD = {}
_ADDAN = []  # (regex, plaka, il)
for _plaka, _il, _diger in ILLER:
    for _ad in [_il] + _diger:
        _s = sadelestir(_ad)
        _TAM_AD[_s] = (_plaka, _il)
        if _s not in ADDAN_TAHMIN_EDILMEZ:
            _ADDAN.append((re.compile(r"\b" + re.escape(_s) + r"\b"), _plaka, _il))
# Uzun adlar önce denensin ("afyonkarahisar" "afyon"dan önce)
_ADDAN.sort(key=lambda x: -len(x[0].pattern))


def il_adindan(metin):
    """Elle ya da Radio Browser'dan gelen il yazısını tanır: 'Istanbul Province' -> (34, 'İstanbul')."""
    s = sadelestir(metin)
    if not s:
        return None
    if s in _TAM_AD:
        return _TAM_AD[s]
    s = re.sub(r"\b(province|ili|il|merkez|turkey|turkiye)\b", " ", s).strip()
    s = " ".join(s.split())
    return _TAM_AD.get(s)


def metinde_il(metin):
    """Radyo adında / etiketlerde geçen ilk il-ilçe adını bulur."""
    s = sadelestir(metin)
    en_iyi = None
    for desen, plaka, il in _ADDAN:
        m = desen.search(s)
        if m and (en_iyi is None or m.start() < en_iyi[0]):
            en_iyi = (m.start(), plaka, il)
    return en_iyi[1:] if en_iyi else None


_PLAKA = {p: (p, il) for p, il, _ in ILLER}


def plakadan_il(ad):
    """
    Yerel radyolar adlarında plaka kodu kullanır: 'Radyo 44' -> Malatya,
    'RADYO ZERGAN (47)' -> Mardin. Sadece bu iki kalıba bakılır; 'Radyo 90',
    'Radyo 80' (80'ler), 'Radyo 2000', "Radyo 45'lik" gibi adlar plaka sayılmaz.
    """
    s = sadelestir(ad)
    m = re.fullmatch(r"radyo ?(\d{2})", s) or re.search(r"\((\d{2})\)", ad or "")
    if m and int(m.group(1)) not in (60, 70, 80):  # 'Radyo 80' genelde 80'ler müziği demek
        return _PLAKA.get(int(m.group(1)))
    return None


def il_bul(ad, bolge="", etiketler="", elle=""):
    """Dönüş: (plaka, il) ya da None"""
    return (il_adindan(elle) or il_adindan(bolge)
            or metinde_il(ad) or plakadan_il(ad) or metinde_il(etiketler))


# ------------------------------------------------------------ Ulusal ------

# Türkiye geneline yayın yapan radyo markaları (radyo adında aranır).
# Bu markaların internet kanalları da (Joy Türk Akustik, Kral Pop, Power Dance...) ulusal sayılır.
ULUSAL_MARKALAR = [
    "trt", "joy fm", "joyfm", "joy turk", "joyturk", "super fm", "super 2", "super2", "metro fm",
    "virgin", "kral fm", "kral pop", "kral turk", "kral world", "kral 45lik", "kralfm", "kralpop",
    "power fm", "power turk", "powerturk", "power dance", "power love", "power pop", "power xl",
    "number1", "number 1", "number one", "numberone", "nr1", "best fm", "fenomen", "pal station",
    "pal nostalji", "show radyo", "show radio", "radyo d", "dream turk", "kafa radyo", "radyo 7",
    "tgrt fm", "ntv radyo", "haber turk radyo", "haberturk radyo", "bloomberg ht", "cnn turk",
    "radyo seymen", "alem fm", "slow turk", "radyo viva", "radyo eksen", "radyo voyage",
    "radyovoyage", "radyo turkuvaz", "a haber", "lig radyo", "radyo gol", "radyo alaturka",
    "mydonose", "retro turk", "pop 90", "pop90", "yol arkadasim", "moral fm", "lalegul fm",
    "akra fm", "diyanet radyo", "radyo trafik",
]
_ULUSAL = [re.compile(r"\b" + re.escape(sadelestir(m)) + r"\b") for m in ULUSAL_MARKALAR]
# Bu adreslerden yayın yapanlar ulusal radyo gruplarıdır
ULUSAL_ADRESLER = ("powerapp.com.tr", "radyofenomen.com", "numberone.com.tr", "streamtheworld.com")


def ulusal_marka_mi(ad):
    s = sadelestir(ad)
    return any(d.search(s) for d in _ULUSAL)


def ulusal_adres_mi(url):
    host = re.sub(r"^https?://", "", (url or "").lower()).split("/")[0].split(":")[0]
    return any(host == a or host.endswith("." + a) for a in ULUSAL_ADRESLER)


def siniflandir(ad, url="", bolge="", etiketler="", elle=""):
    """
    Bir Türk radyosunu sınıflar. Dönüş:
      ("il", (plaka, il))   -> yerel radyo, ili belli
      ("ulusal", None)      -> Türkiye geneli yayın yapan radyo
      ("belirsiz", None)    -> internet radyosu ya da ili anlaşılamayan yerel radyo

    Sıra: elle yazılan > ulusal marka > addaki il/ilçe/plaka > ulusal sunucu > Radio Browser ili > etiket.
    TRT'nin bölge radyoları (TRT Antalya, TRT Erzurum...) ilinde kalır.
    """
    if sadelestir(elle) == "ulusal":
        return "ulusal", None
    il = il_adindan(elle)
    if il:
        return "il", il
    if ulusal_marka_mi(ad):
        if re.search(r"\btrt\b", sadelestir(ad)):
            bolge_ili = metinde_il(ad)
            if bolge_ili:
                return "il", bolge_ili
        return "ulusal", None
    # Adında il/ilçe geçen radyo, ulusal grubun sunucusunda yayın yapsa da yereldir (ör. AFN İncirlik)
    il = metinde_il(ad) or plakadan_il(ad)
    if il:
        return "il", il
    if ulusal_adres_mi(url):
        return "ulusal", None
    il = il_bul(ad, bolge, etiketler)
    if il:
        return "il", il
    return "belirsiz", None


def il_dosya_adi(plaka, il):
    """(34, 'İstanbul') -> '34_Istanbul'"""
    return f"{plaka:02d}_{sadelestir(il).title().replace(' ', '_')}"


ULUSAL_DOSYA = "00_Ulusal"
BELIRSIZ_DOSYA = "99_Il_Belirsiz"
