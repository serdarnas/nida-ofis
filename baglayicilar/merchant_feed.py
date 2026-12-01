#!/usr/bin/env python3
"""Google Merchant Center ürün beslemesi (RSS 2.0 + g: alanları) üretici: nidazeytin.com için. Yalnız stdlib, yalnız GET.

python baglayicilar/merchant_feed.py            # önce site_xml.py çalıştırılmış olmalı; cikti/merchant/feed.xml + rapor.json
python baglayicilar/merchant_feed.py --kuru     # ağ yok: yalnız önbellekteki URL haritasıyla besleme/rapor üret

Veri: ürün alanları (başlık, fiyat, stok, barkod, görsel) `veri/nidazeytin/urunler.json`'dan (siteden XML ile çekilmiş); XML'de ürün BAĞLANTISI
(URL) olmadığından site haritasındaki (`sitemap.xml` -> `urunler*.xml`) ürün sayfaları gezilir ve her sayfanın JSON-LD `Product` bloğundaki `sku`
(= XML `Kod`) ile eşlenir. Eşleme `veri/nidazeytin/urun_url.json` önbelleğine yazılır; sonraki çalıştırmada yalnız yeni/değişen sayfalar çekilir.
Sayfadaki JSON-LD fiyat/stok bilgisi XML ile çapraz kontrol edilir (uyumsuzluk Merchant Center'da "fiyat uyuşmazlığı" ret nedenidir).

Kurallar (tahmin yok):
- URL'si bulunamayan, görselsiz, fiyatsız, arşivli (Durum != 1) ürün beslemeye GİRMEZ; nedeni raporlanır.
- GTIN yalnız geçerli sağlama haneli (8/12/13/14) barkodlarla yazılır; yoksa/geçersizse `mpn` (= Kod) + marka gider, GTIN uydurulmaz.
- `google_product_category` TAHMİN EDİLMEZ (geçersiz değer reddettirir): yalnız `veri/merchant.json` `kategori_esleme` ile verilirse yazılır.
- Stok 0 ya da sayfa "OutOfStock" ise `out_of_stock`. Varyantlı ürünler (varyant başına URL yok) üst ürün olarak girer ve raporlanır.
- Besleme DOSYASI üretilir; Merchant Center'a yüklemek/zamanlamak kullanıcıdadır (sistem yayınlamaz, hesaba bağlanmaz).

Güvenlik: yalnız nidazeytin.com https; XML güvenli çözülür (DOCTYPE/ENTITY reddedilir); sayfa başına 0,4 sn bekleme, çalıştırma başına en çok 200 sayfa.
"""
import argparse
import hashlib
import json
import os
import re
import sys
import time
import unicodedata
import xml.etree.ElementTree as ET
from urllib.parse import urlparse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from baglayicilar import site_xml, temel  # noqa: E402
from baglayicilar.temel import BaglayiciHatasi  # noqa: E402
import ortak  # noqa: E402

SITEMAP = "https://www.nidazeytin.com/sitemap.xml"
IZINLI_HOSTLAR = site_xml.IZINLI_HOSTLAR
VERI_KOK = os.path.join(ortak.KOK, "veri")
ONBELLEK = os.path.join(VERI_KOK, "nidazeytin", "urun_url.json")
AYAR_DOSYASI = os.path.join(VERI_KOK, "merchant.json")
CIKTI_DIZINI = os.path.join(ortak.CIKTI_DIZINI, "merchant")
NS_G = "http://base.google.com/ns/1.0"
MAKS_SAYFA = 200
BEKLEME_SN = 0.4
BASLIK_MAKS, ACIKLAMA_MAKS, EK_GORSEL_MAKS = 150, 5000, 10
_LD = re.compile(r'<script[^>]*type=["\']application/ld\+json["\'][^>]*>(.*?)</script>', re.S | re.I)
_ETIKET = re.compile(r"<[^>]+>")

VARSAYILAN = {"haric_sku": [], "marka": None, "kategori_esleme": {}, "para": "TRY", "https_gorsel": True,
              "yalniz_stokta": False, "kondisyon": "new"}


def ayar_yukle(yol=None):
    try:
        with open(yol or AYAR_DOSYASI, encoding="utf-8") as f:
            a = json.load(f)
    except FileNotFoundError:
        return json.loads(json.dumps(VARSAYILAN))
    except ValueError as e:
        raise BaglayiciHatasi(f"veri/merchant.json okunamadı: {e}") from e
    return {**VARSAYILAN, **{k: v for k, v in a.items() if not k.startswith("_")}}


# ---------- site haritası ve sayfa JSON-LD ----------

def _yerel(tag):
    return tag.rsplit("}", 1)[-1]


def _izinli_url(loc):
    p = urlparse(loc)
    return p.scheme == "https" and p.hostname in IZINLI_HOSTLAR


def sitemap_urunleri(ist, sitemap=SITEMAP):
    """sitemap.xml (dizin ya da doğrudan urlset) -> `urunler*.xml` -> [(url, lastmod)]. Yalnız izinli https hostlar."""
    kok = site_xml.xml_coz(ist.al_ham(sitemap, {}, "sitemap"), kok_etiket=None)
    if _yerel(kok.tag) == "urlset":
        kaynaklar = [kok]
    elif _yerel(kok.tag) == "sitemapindex":
        kaynaklar = []
        for e in kok:
            loc = (e.findtext("{*}loc") or "").strip()
            if _yerel(e.tag) == "sitemap" and _izinli_url(loc) and "/urunler" in urlparse(loc).path:
                kaynaklar.append(site_xml.xml_coz(ist.al_ham(loc, {}, "urunler_sitemap"), kok_etiket="urlset"))
    else:
        raise BaglayiciHatasi(f"beklenmeyen sitemap kökü: {kok.tag!r}")
    sonuc = []
    for k in kaynaklar:
        for u in k:
            loc = (u.findtext("{*}loc") or "").strip()
            if _yerel(u.tag) == "url" and loc and _izinli_url(loc):
                sonuc.append((loc, (u.findtext("{*}lastmod") or "").strip()))
    return sonuc


def _bozuk_ld(blok):
    if not re.search(r'"@type"\s*:\s*"Product"', blok):
        return None
    al = lambda k: (re.search(r'"%s"\s*:\s*"([^"]*)"' % k, blok) or [None, None])[1]  # noqa: E731
    sku = al("sku")
    if not sku:
        return None
    try:
        fiyat = float(al("price").replace(",", "")) if al("price") else None
    except ValueError:
        fiyat = None
    return {"sku": sku.strip(), "fiyat": fiyat, "para": al("priceCurrency"),
            "uygunluk": (al("availability") or "").rsplit("/", 1)[-1] or None, "bozuk_json": True}


def sayfa_bilgisi(metin):
    """Ürün sayfasının JSON-LD `Product` bloğu: sku, fiyat, para, uygunluk. Bulunamazsa None."""
    for m in _LD.findall(metin or ""):
        try:
            j = json.loads(m)
        except ValueError:
            bilgi = _bozuk_ld(m)       # geçersiz JSON (ör. yorumlarda kaçışsız karakter): anahtar alanları metinden çıkar
            if bilgi:
                return bilgi
            continue
        for x in (j if isinstance(j, list) else j.get("@graph", [j]) if isinstance(j, dict) else []):
            if isinstance(x, dict) and x.get("@type") in ("Product", "ProductGroup") and x.get("sku"):
                o = x.get("offers") or {}
                o = o[0] if isinstance(o, list) and o else o if isinstance(o, dict) else {}
                try:
                    fiyat = float(str(o.get("price")).replace(",", "")) if o.get("price") not in (None, "") else None
                except ValueError:
                    fiyat = None
                return {"sku": str(x["sku"]).strip(), "fiyat": fiyat, "para": o.get("priceCurrency"),
                        "uygunluk": str(o.get("availability") or "").rsplit("/", 1)[-1] or None}
    return None


def url_haritasi(ist, onbellek_yolu=None, bekle=BEKLEME_SN, maks=MAKS_SAYFA, uyku=time.sleep):
    """sku -> {url, lastmod, sayfa}. Önbellek: yalnız yeni/değişen (lastmod) sayfalar çekilir."""
    yol = onbellek_yolu or ONBELLEK
    try:
        with open(yol, encoding="utf-8") as f:
            onb = json.load(f)
    except (OSError, ValueError):
        onb = {}
    sayfalar = onb.get("sayfalar", {})
    hatalar, cekilen = {}, 0
    yeni = {}
    for url, lastmod in sitemap_urunleri(ist):
        e = sayfalar.get(url)
        if e and e.get("lastmod") == lastmod and e.get("sayfa"):
            yeni[url] = e
            continue
        if cekilen >= maks:
            hatalar[url] = "çalıştırma başına sayfa sınırı"
            continue
        cekilen += 1
        try:
            bilgi = sayfa_bilgisi(ist.al_ham(url, {}, "urun_sayfasi").decode("utf-8", "replace"))
        except BaglayiciHatasi as ex:
            hatalar[url] = str(ex)[:120]
            uyku(bekle)
            continue
        if bilgi is None:
            hatalar[url] = "JSON-LD Product (sku) bulunamadı"
        else:
            yeni[url] = {"lastmod": lastmod, "sayfa": bilgi}
        uyku(bekle)
    harita = {}
    for url, e in yeni.items():
        sku = e["sayfa"]["sku"]
        if sku in harita:
            hatalar[url] = f"aynı sku ({sku}) birden çok sayfada"
            continue
        harita[sku] = {"url": url, "lastmod": e["lastmod"], "sayfa": e["sayfa"]}
    os.makedirs(os.path.dirname(yol), exist_ok=True)
    temel.yaz(os.path.basename(yol), {"sayfalar": yeni}, os.path.dirname(yol))
    return harita, hatalar, cekilen


# ---------- alan üretimi ----------

def gtin_gecerli(s):
    s = str(s or "").strip()
    if not s.isdigit() or len(s) not in (8, 12, 13, 14):
        return False
    d = [int(c) for c in s]
    kontrol = d.pop()
    toplam = sum(x * (3 if i % 2 == 0 else 1) for i, x in enumerate(reversed(d)))
    return (10 - toplam % 10) % 10 == kontrol


def _slug(s):
    s = str(s).translate(str.maketrans("ıİşŞğĞüÜöÖçÇ", "iissgguuoocc"))
    return re.sub(r"[^a-z0-9]+", "-", unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower()).strip("-")


def urun_id(kod):
    """Kararlı, ≤50 karakter, boşluksuz kimlik: güvenli kodlar olduğu gibi, diğerleri slug + sabit özet."""
    if re.fullmatch(r"[A-Za-z0-9_\-.]{1,50}", kod):
        return kod
    return f"{_slug(kod)[:42] or 'urun'}-{hashlib.sha1(kod.encode('utf-8')).hexdigest()[:6]}"


def baslik_kirp(b, maks=BASLIK_MAKS):
    b = re.sub(r"\s+", " ", b).strip()
    return b if len(b) <= maks else b[:maks].rsplit(" ", 1)[0].rstrip(" -,")


def duz_metin(*adaylar):
    import html as h
    for a in adaylar:
        t = re.sub(r"\s+", " ", h.unescape(_ETIKET.sub(" ", h.unescape(a or "")))).strip()
        if t:
            return t[:ACIKLAMA_MAKS]
    return ""


def para(x, birim):
    return f"{float(x):.2f} {birim}"


def https_yap(url, ayar):
    if ayar.get("https_gorsel") and url.startswith("http://") and urlparse(url).hostname in IZINLI_HOSTLAR:
        return "https://" + url[len("http://"):]
    return url


def besleme_ogesi(u, bilgi, ayar):
    """(oge, uyarilar) ya da (None, neden). u: site ürünü (urunler.json), bilgi: url_haritasi girdisi ya da None."""
    if u["sku"] in set(ayar.get("haric_sku") or []):
        return None, "haric_sku ayarıyla dışarıda"
    if u.get("arsivli"):
        return None, "arşivli/pasif ürün (Durum != 1)"
    if not bilgi:
        return None, "ürün sayfası (URL) bulunamadı: site haritasındaki sayfalarda bu sku yok"
    if not u.get("gorsel"):
        return None, "görsel yok"
    if not u.get("liste_fiyati"):
        return None, "fiyat yok"
    if not u.get("baslik"):
        return None, "başlık yok"
    uyari = []
    birim = ayar.get("para") or "TRY"
    stok_var = u["stok"] > 0 and (bilgi["sayfa"].get("uygunluk") or "InStock") != "OutOfStock"
    if ayar.get("yalniz_stokta") and not stok_var:
        return None, "stokta değil (yalniz_stokta açık)"
    sayfa_fiyat = bilgi["sayfa"].get("fiyat")
    if sayfa_fiyat is not None and abs(sayfa_fiyat - u["satis_fiyati"]) > 0.01 and abs(sayfa_fiyat - u["liste_fiyati"]) > 0.01:
        uyari.append(f"fiyat uyuşmazlığı: XML {u['satis_fiyati']:.2f}, sayfa {sayfa_fiyat:.2f} (Merchant Center bunu reddeder)")
    if bilgi["sayfa"].get("uygunluk") == "OutOfStock" and u["stok"] > 0:
        uyari.append("sayfa OutOfStock ama XML stok > 0: out_of_stock yazıldı")
    if u["stok"] == 0:
        uyari.append("stok 0: out_of_stock")
    if bilgi["sayfa"].get("bozuk_json"):
        uyari.append("sayfanın JSON-LD yapısal verisi GEÇERSİZ JSON: Google okuyamaz (genelde yorum metnindeki kaçışsız karakter)")
    if len(u["baslik"]) > BASLIK_MAKS:
        uyari.append(f"başlık {len(u['baslik'])} karakter: {BASLIK_MAKS}'e kısaltıldı")
    if u.get("varyantlar"):
        uyari.append(f"{len(u['varyantlar'])} varyantı var: varyant başına URL yok, üst ürün olarak girdi")
    g = {"id": urun_id(u["sku"]), "title": baslik_kirp(u["baslik"]), "description": duz_metin(u.get("aciklama_metni"), u.get("kisa_tanim"), u["baslik"]),
         "link": bilgi["url"], "image_link": https_yap(u["gorsel"], ayar), "availability": "in_stock" if stok_var else "out_of_stock",
         "condition": ayar.get("kondisyon", "new"), "brand": ayar.get("marka") or u.get("marka") or "Nida Zeytin", "mpn": u["sku"][:70]}
    if u["satis_fiyati"] and u["satis_fiyati"] < u["liste_fiyati"]:
        g["price"], g["sale_price"] = para(u["liste_fiyati"], birim), para(u["satis_fiyati"], birim)
    else:
        g["price"] = para(u["liste_fiyati"], birim)
    if gtin_gecerli(u.get("barkod")):
        g["gtin"] = u["barkod"].strip()
    else:
        uyari.append("geçerli GTIN yok" + (" (barkod geçersiz)" if u.get("barkod") else "") + ": mpn + marka ile gönderildi")
    if u.get("kategori"):
        g["product_type"] = u["kategori"][:750]
        gpc = (ayar.get("kategori_esleme") or {}).get(u["kategori"].split(">")[0].strip()) or (ayar.get("kategori_esleme") or {}).get(u["kategori"])
        if gpc:
            g["google_product_category"] = str(gpc)
    ek = [https_yap(x, ayar) for x in u.get("gorseller", [])[1:EK_GORSEL_MAKS + 1]]
    if ek:
        g["additional_image_link"] = ek
    return g, uyari


def besleme_xml(ogeler, site="https://www.nidazeytin.com/", baslik="Nida Zeytin ürünleri"):
    ET.register_namespace("g", NS_G)
    rss = ET.Element("rss", {"version": "2.0"})
    ch = ET.SubElement(rss, "channel")
    ET.SubElement(ch, "title").text = baslik
    ET.SubElement(ch, "link").text = site
    ET.SubElement(ch, "description").text = "Google Merchant Center ürün beslemesi (kodla üretildi)"
    for o in ogeler:
        it = ET.SubElement(ch, "item")
        for k, v in o.items():
            for deger in (v if isinstance(v, list) else [v]):
                ET.SubElement(it, f"{{{NS_G}}}{k}").text = str(deger)
    ET.indent(rss)
    return ET.tostring(rss, encoding="utf-8", xml_declaration=True)


# ---------- çalıştırma ----------

def calistir(ist=None, dizin=None, veri_kok=None, ayar=None, onbellek_yolu=None, kuru=False, bekle=BEKLEME_SN, uyku=time.sleep):
    ayar = ayar or ayar_yukle()
    kok = veri_kok or VERI_KOK
    yol_u = os.path.join(kok, "nidazeytin", "urunler.json")
    try:
        with open(yol_u, encoding="utf-8") as f:
            urunler = json.load(f)
    except (OSError, ValueError) as e:
        raise BaglayiciHatasi("veri/nidazeytin/urunler.json yok: önce `python baglayicilar/site_xml.py` çalıştır") from e
    onb = onbellek_yolu or os.path.join(kok, "nidazeytin", "urun_url.json")
    if kuru:
        try:
            with open(onb, encoding="utf-8") as f:
                sayfalar = json.load(f).get("sayfalar", {})
        except (OSError, ValueError):
            sayfalar = {}
        harita = {e["sayfa"]["sku"]: {"url": url, "lastmod": e.get("lastmod"), "sayfa": e["sayfa"]} for url, e in sayfalar.items() if e.get("sayfa")}
        sayfa_hatalari, cekilen = {}, 0
    else:
        ist = ist or temel.HttpIstemci(IZINLI_HOSTLAR, {"User-Agent": "AjanOfisi/1.0", "Accept": "text/html,application/xml"})
        harita, sayfa_hatalari, cekilen = url_haritasi(ist, onb, bekle, uyku=uyku)
    ogeler, haric, uyarilar = [], {}, {}
    for u in urunler:
        g, ek = besleme_ogesi(u, harita.get(u["sku"]), ayar)
        if g is None:
            haric[u["sku"]] = ek
        else:
            ogeler.append(g)
            if ek:
                uyarilar[u["sku"]] = ek
    kimlikler = [o["id"] for o in ogeler]
    if len(set(kimlikler)) != len(kimlikler):
        raise BaglayiciHatasi("beslemede yinelenen id var (SKU çakışması)")
    haritada_olmayan = sorted(set(harita) - {u["sku"] for u in urunler})
    cikti = dizin or CIKTI_DIZINI
    os.makedirs(cikti, exist_ok=True)
    xml_yol = os.path.join(cikti, "feed.xml")
    with open(xml_yol, "wb") as f:
        f.write(besleme_xml(ogeler))
    rapor = {"olusturma": time.strftime("%Y-%m-%dT%H:%M:%S"), "urun_xml": len(urunler), "beslemede": len(ogeler),
             "haric": haric, "uyarilar": uyarilar, "sayfa_hatalari": sayfa_hatalari, "cekilen_sayfa": cekilen,
             "sitemap_de_olup_xml_de_olmayan_sku": haritada_olmayan,
             "stokta_degil": sorted(o["id"] for o in ogeler if o["availability"] == "out_of_stock"),
             "gtin_yok": sorted(o["id"] for o in ogeler if "gtin" not in o),
             "bozuk_jsonld_sayfalar": sorted(bilgi_["url"] for bilgi_ in harita.values() if bilgi_["sayfa"].get("bozuk_json")),
             "kategori_eslemesi_yok": sum(1 for o in ogeler if "google_product_category" not in o),
             "not": ("Dosya yayınlanmadı: Merchant Center'a elle yükle ya da zamanlanmış getirme için kendi sunucunda barındır. "
                     "google_product_category verilmedi (veri/merchant.json kategori_esleme ile eklenebilir)."),
             "dosya": os.path.relpath(xml_yol, ortak.KOK)}
    temel.yaz("rapor.json", rapor, cikti)
    return xml_yol, rapor


def main():
    ap = argparse.ArgumentParser(description="Google Merchant Center beslemesi (nidazeytin.com)")
    ap.add_argument("--kuru", action="store_true", help="ağ yok: yalnız önbellekteki URL haritasıyla üret")
    a = ap.parse_args()
    try:
        yol, r = calistir(kuru=a.kuru)
    except BaglayiciHatasi as e:
        raise SystemExit(f"Merchant besleme: {e}")
    print(f"besleme: {r['dosya']} · {r['beslemede']}/{r['urun_xml']} ürün · çekilen sayfa {r['cekilen_sayfa']}")
    print(f"hariç {len(r['haric'])} · uyarılı {len(r['uyarilar'])} · stokta değil {len(r['stokta_degil'])} · GTIN'siz {len(r['gtin_yok'])} · sayfa hatası {len(r['sayfa_hatalari'])}")
    for sku, neden in list(r["haric"].items())[:10]:
        print(f"  hariç: {sku}: {neden}")


if __name__ == "__main__":
    main()
