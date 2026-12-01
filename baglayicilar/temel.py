"""Pazaryeri bağlayıcılarının ortak, kanaldan bağımsız parçaları (yalnız stdlib).

- HttpIstemci: GET; POST yalnız açıkça izinli (host, yol) çiftlerine (token / salt-okuma sorgusu), https + host beyaz listesi, yeniden deneme, sır sızdırmayan hata mesajı
- yaz: atomik JSON yazımı
- katalog_oku / ozet_uret: veri/urunler.csv ile birleşik, kodla hesaplanan özet (model hesap yapmaz)
"""
import csv
import http.client
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import defaultdict
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ortak  # noqa: E402  (.env'i ortam değişkenine yükler)

TR = timezone(timedelta(hours=3))
ZAMAN_ASIMI = 30
MAKS_DENEME = 4
MAKS_YANIT_BAYT = 30 * 1024 * 1024
DILIM_GUN = 14
MAKS_GUN = 120
DUSUK_STOK_ESIGI = 5
URUNLER_CSV = os.path.join(ortak.KOK, "veri", "urunler.csv")


class BaglayiciHatasi(Exception):
    pass


class _SinirliYonlendirme(urllib.request.HTTPRedirectHandler):
    """Yönlendirmeler yalnız https ve izinli hostlara gidebilir (açık yönlendirme/SSRF'e karşı)."""

    def __init__(self, izinli):
        self._izinli = set(izinli)

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        p = urllib.parse.urlparse(newurl)
        if p.scheme != "https" or p.hostname not in self._izinli:
            raise urllib.error.HTTPError(newurl, code, "yönlendirme izinli değil", headers, fp)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class HttpIstemci:
    """Yalnız GET yapan ince HTTP istemcisi. `http_al` testlerde sahte API ile değiştirilir."""

    def __init__(self, izinli_hostlar, basliklar, http_al=None, uyku=time.sleep, izinli_post=()):
        """izinli_post: {(host, yol)}: yalnız bu uçlara POST atılabilir (salt-okuma sorguları ve token alma).
        Mağazayı değiştiren hiçbir uç buraya konmaz; liste dışı POST kodda reddedilir."""
        self._izinli = set(izinli_hostlar)
        self._izinli_post = set(izinli_post)
        self._basliklar = dict(basliklar)
        self._http_al = http_al or self._gercek_http
        self._uyku = uyku

    def _gercek_http(self, url, basliklar, govde=None):
        istek = urllib.request.Request(url, headers=basliklar, data=govde,
                                       method="GET" if govde is None else "POST")
        acici = urllib.request.build_opener(_SinirliYonlendirme(self._izinli))
        with acici.open(istek, timeout=ZAMAN_ASIMI) as yanit:
            veri = yanit.read(MAKS_YANIT_BAYT + 1)
            if len(veri) > MAKS_YANIT_BAYT:
                raise BaglayiciHatasi("yanıt çok büyük")
            return yanit.status, veri

    def al_url(self, taban_url, sorgu, etiket):
        url = taban_url + ("?" + urllib.parse.urlencode(sorgu) if sorgu else "")
        ayrik = urllib.parse.urlparse(url)
        if ayrik.scheme != "https" or ayrik.hostname not in self._izinli:
            raise BaglayiciHatasi("beklenmeyen host")
        return self._istek(url, etiket, self._basliklar, None)

    def al_ham(self, taban_url, sorgu, etiket):
        """GET; JSON çözmeden ham baytlar (XML vb.). Aynı https/host beyaz listesi ve yeniden deneme."""
        url = url_kodla(taban_url + ("?" + urllib.parse.urlencode(sorgu) if sorgu else ""))
        ayrik = urllib.parse.urlparse(url)
        if ayrik.scheme != "https" or ayrik.hostname not in self._izinli:
            raise BaglayiciHatasi("beklenmeyen host")
        return self._istek(url, etiket, self._basliklar, None, ham=True)

    def durum_al(self, url, etiket="sayfa"):
        """GET: (HTTP kodu, bayt). 404/403 gibi kodlar HATA SAYILMAZ (denetim için); ağ hatası/5xx/429 yeniden denenir, sonunda kod 0 döner."""
        url = url_kodla(url)
        ayrik = urllib.parse.urlparse(url)
        if ayrik.scheme != "https" or ayrik.hostname not in self._izinli:
            raise BaglayiciHatasi("beklenmeyen host")
        kod, veri = 0, b""
        for deneme in range(1, MAKS_DENEME + 1):
            try:
                kod, veri = self._http_al(url, self._basliklar)
            except urllib.error.HTTPError as e:
                kod = e.code
                try:
                    veri = e.read(MAKS_YANIT_BAYT) if hasattr(e, "read") else b""
                except Exception:
                    veri = b""
            except UnicodeError:                       # kodlanamayan adres: yeniden denemenin anlamı yok
                return 0, b""
            except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException):
                kod, veri = 0, b""
            if kod in (0, 429, 500, 502, 503, 504) and deneme < MAKS_DENEME:
                self._uyku(2 ** deneme)
                continue
            return kod, veri
        return kod, veri

    def post_url(self, url, govde, icerik_tipi, etiket, basliklar=None):
        """Yalnız `izinli_post` listesindeki (host, yol) uçlarına POST. `govde` bytes."""
        ayrik = urllib.parse.urlparse(url)
        if ayrik.scheme != "https" or (ayrik.hostname, ayrik.path) not in self._izinli_post:
            raise BaglayiciHatasi("POST bu uca izinli değil")
        b = {**(self._basliklar if basliklar is None else basliklar), "Content-Type": icerik_tipi}
        return self._istek(url, etiket, b, govde)

    def _istek(self, url, etiket, basliklar, govde, ham=False):
        for deneme in range(1, MAKS_DENEME + 1):
            try:
                if govde is None:
                    kod, yanit = self._http_al(url, basliklar)
                else:
                    kod, yanit = self._http_al(url, basliklar, govde)
            except urllib.error.HTTPError as e:
                kod, yanit = e.code, b""
            except (urllib.error.URLError, TimeoutError, OSError, http.client.HTTPException):
                kod, yanit = 0, b""
            if kod == 200 and ham:
                return yanit
            if kod == 200:
                try:
                    return json.loads(yanit.decode("utf-8"))
                except (ValueError, UnicodeDecodeError) as e:
                    raise BaglayiciHatasi(f"{etiket}: yanıt JSON değil") from e
            if kod in (401, 403):
                raise BaglayiciHatasi(f"{etiket}: kimlik reddedildi (HTTP {kod}); anahtar/secret ve API yetkisini kontrol et")
            if kod in (0, 429, 500, 502, 503, 504) and deneme < MAKS_DENEME:
                self._uyku(2 ** deneme)
                continue
            raise BaglayiciHatasi(f"{etiket} isteği başarısız (HTTP {kod or 'ağ hatası'})")
        raise BaglayiciHatasi(f"{etiket} isteği başarısız")


def url_kodla(url):
    """ASCII dışı karakterli adresleri (ör. Türkçe harfli blog yolları) yüzde-kodlar; mevcut %XX dizilerine dokunmaz."""
    p = urllib.parse.urlsplit(url)
    yol = urllib.parse.quote(p.path, safe="/%:@!$&'()*+,;=-._~")
    sorgu = urllib.parse.quote(p.query, safe="=&%:@!$'()*+,;/?-._~")
    return urllib.parse.urlunsplit((p.scheme, p.netloc, yol, sorgu, ""))


def sayi(x):
    return float(x) if isinstance(x, (int, float)) and not isinstance(x, bool) else 0.0


def ilk(d, *anahtarlar, varsayilan=None):
    """Sözlükte sırayla denenen takma adlardan ilk dolu olanı döndürür (belge sürümleri arası tolerans)."""
    if isinstance(d, dict):
        for k in anahtarlar:
            if d.get(k) not in (None, ""):
                return d[k]
    return varsayilan


def zaman_dilimleri(gun, simdi=None, dilim_gun=DILIM_GUN, maks_gun=MAKS_GUN):
    simdi = simdi or datetime.now(TR)
    gun = max(1, min(int(gun), maks_gun))
    bitis, kalan, dilimler = simdi, gun, []
    while kalan > 0:
        adim = min(dilim_gun, kalan)
        baslangic = bitis - timedelta(days=adim)
        dilimler.append((baslangic, bitis))
        bitis, kalan = baslangic, kalan - adim
    return dilimler


def yaz(ad, veri, dizin):
    os.makedirs(dizin, exist_ok=True)
    yol = os.path.join(dizin, ad)
    gecici = yol + ".tmp"
    with open(gecici, "w", encoding="utf-8") as f:
        json.dump(veri, f, ensure_ascii=False, indent=1)
    os.replace(gecici, yol)
    return yol


def katalog_yolu():
    """Gerçek maliyet/stok verisi `urunler.local.csv`'de tutulur (git'e girmez); varsa şablonun yerine o okunur."""
    yerel = os.path.join(os.path.dirname(URUNLER_CSV), "urunler.local.csv")
    return yerel if os.path.isfile(yerel) else URUNLER_CSV


def katalog_oku(yol=None):
    yol = yol or katalog_yolu()
    if not os.path.isfile(yol):
        return {}
    with open(yol, encoding="utf-8-sig", newline="") as f:
        return {s["sku"]: s for s in csv.DictReader(f) if s.get("sku")}


def sema_cikar(x, derinlik=0):
    """Yalnız anahtar adları ve tipler (DEĞER YOK): canlı yanıt şeklini PII sızdırmadan görmek için."""
    if isinstance(x, dict):
        return {k: sema_cikar(v, derinlik + 1) for k, v in x.items()} if derinlik < 5 else "dict"
    if isinstance(x, list):
        return [sema_cikar(x[0], derinlik + 1)] if x and derinlik < 5 else ("list[]" if not x else "list")
    return type(x).__name__


def ozet_uret(siparisler, urunler, sorular, katalog, iptal_mi, iade_mi, simdi=None):
    """Sade sipariş/ürün/soru listelerinden özet. Şema tüm kanallar için aynıdır."""
    katalog = katalog or {}
    sku_satis = defaultdict(lambda: {"urun": "", "adet": 0, "ciro": 0.0, "iptal_adet": 0, "iade_adet": 0})
    gecerli = iptal = iade = 0
    ciro = 0.0
    for p in siparisler:
        if iptal_mi(p["durum"]):
            iptal += 1
        elif iade_mi(p["durum"]):
            iade += 1
        else:
            gecerli += 1
            ciro += p["odenen_tutar"]
        for s in p["satirlar"]:
            k = sku_satis[s["sku"] or s["barkod"] or "?"]
            k["urun"] = k["urun"] or s["urun"]
            if iptal_mi(p["durum"]) or iptal_mi(s["durum"]):
                k["iptal_adet"] += s["adet"]
            elif iade_mi(p["durum"]) or iade_mi(s["durum"]):
                k["iade_adet"] += s["adet"]
            else:
                k["adet"] += s["adet"]
                k["ciro"] += s["tutar"]
    en_cok = sorted(({"sku": k, **{**v, "ciro": round(v["ciro"], 2)}} for k, v in sku_satis.items()),
                    key=lambda x: x["ciro"], reverse=True)[:20]
    dusuk = [u for u in urunler if u["satista"] and not u["arsivli"] and u["stok"] <= DUSUK_STOK_ESIGI]
    katalogsuz = [u["sku"] or u["barkod"] for u in urunler if katalog and (u["sku"] not in katalog)]
    maliyetsiz = [k for k, v in katalog.items() if not (v.get("birim_maliyet_tl") or "").strip()]
    return {
        "olusturma": (simdi or datetime.now(TR)).isoformat(timespec="seconds"),
        "siparis_paketi": len(siparisler),
        "gecerli_paket": gecerli, "iptal_paket": iptal, "iade_paket": iade,
        "gecerli_ciro_tl": round(ciro, 2),
        "iptal_orani": round(iptal / len(siparisler), 4) if siparisler else None,
        "en_cok_satanlar": en_cok,
        "dusuk_stok": [{"sku": u["sku"], "baslik": u["baslik"], "stok": u["stok"]} for u in dusuk],
        "onaysiz_urun": [u["sku"] or u["barkod"] for u in urunler if not u["onayli"] and not u["arsivli"]],
        "bekleyen_soru": len(sorular),
        "katalogda_olmayan_sku": katalogsuz[:50],
        "maliyeti_bos_sku": maliyetsiz,
        "not": "Hesaplar kodla yapıldı. Maliyeti boş SKU için marj hesaplanamaz; 'Eksik veri' olarak raporla.",
    }


def calistir_kaynaklar(kaynaklar, sadece, dizin, katalog, ozet_fn, desteklenmeyen=None):
    """Kanal bağımsız çekim döngüsü.

    kaynaklar: {ad: (dosya, cek_fonksiyonu)} sıralı. Bir kaynak BaglayiciHatasi verirse diğerleri yazılmaya devam
    eder; hata ozet.json -> kaynak_hatalari'na girer. Hepsi düşerse hata fırlatılır.
    desteklenmeyen: {ad: neden}: bilerek çekilmeyen kaynaklar (ozet'te "desteklenmeyen" olarak görünür).
    ozet_fn(veriler: dict, katalog) -> ozet sözlüğü.
    """
    veriler, hatalar, yazilan = {}, {}, []
    for ad, (dosya, cek) in kaynaklar.items():
        if sadece not in ("hepsi", ad):
            continue
        try:
            veriler[ad] = cek()
        except BaglayiciHatasi as e:
            hatalar[ad] = str(e)
            continue
        yazilan.append(yaz(dosya, veriler[ad], dizin))
    if sadece == "hepsi":
        ozet = ozet_fn(veriler, katalog if katalog is not None else katalog_oku())
        ozet["kaynak_hatalari"] = hatalar
        if desteklenmeyen:
            ozet["desteklenmeyen"] = desteklenmeyen
        eksik = sorted(set(kaynaklar) - set(veriler))
        if eksik:
            ozet["not"] += f" UYARI: {', '.join(eksik)} çekilemedi; ilgili sayılar eksik/0 görünür, kaynak_hatalari'na bak."
        yazilan.append(yaz("ozet.json", ozet, dizin))
    if hatalar and not veriler:
        raise BaglayiciHatasi("hiçbir kaynak çekilemedi: " + "; ".join(hatalar.values()))
    return yazilan, hatalar


def sema_yaz(sorgular):
    """sorgular: {ad: (cek_fonksiyonu, liste_cikar_fonksiyonu)}. Yalnız alan adları/tipler basar, değer basmaz."""
    sonuc = {}
    for ad, (cek, liste_cikar) in sorgular.items():
        try:
            veri = cek()
            kayit = liste_cikar(veri)
            sonuc[ad] = {"sarmal_anahtarlar": sorted(veri) if isinstance(veri, dict) else "liste",
                         "kayit_sayisi": len(kayit), "ilk_kayit": sema_cikar(kayit[0]) if kayit else None}
        except BaglayiciHatasi as e:
            sonuc[ad] = {"hata": str(e)}
    print(json.dumps(sonuc, ensure_ascii=False, indent=1))
