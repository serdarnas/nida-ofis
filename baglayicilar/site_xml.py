#!/usr/bin/env python3
"""nidazeytin.com ürün XML dışa aktarımı (Softtr `xmlexport`) içe aktarıcısı: yalnız stdlib, yalnız GET, herkese açık adres.

python baglayicilar/site_xml.py              # veri/nidazeytin/{urunler,siparisler,ozet}.json
python baglayicilar/site_xml.py --katalog    # + veri/urunler.local.csv'yi site ürünleriyle doldur/birleştir (maliyetlere dokunmaz)
python baglayicilar/site_xml.py --sema       # yalnız etiket adları ve sayılar (içerik yok)

Kaynak: kendi sitenin XML'i. Adres `NIDAZEYTIN_XML_URL` ile değiştirilebilir (yalnız nidazeytin.com, https). XML'de sipariş ve ürün
bağlantısı (URL) YOKTUR: yalnız ürünler. Sitedeki fiyatın KDV DAHİL olduğu varsayılır (tüketici sitesi): sitede doğrula.
Sitedeki stok bir SATIŞ KANALI stoğudur; ana stok değildir, `urunler.local.csv` `stok_adet` bu yüzden DOLDURULMAZ.

Güvenlik: yalnız `www.nidazeytin.com`/`nidazeytin.com` hostları, https; yanıt en çok 30 MB; XML'de DOCTYPE/ENTITY (XXE, "billion laughs")
varsa REDDEDİLİR; kimlik gerekmez, çerez saklanmaz.
Çıktı şeması pazaryeri bağlayıcılarıyla aynıdır (kanal adı: `nidazeytin`): marj, stok senkronu, listeleme ve fiyat karşılaştırması bunu kullanır.
"""
import argparse
import csv
import html
import json
import os
import re
import sys
import time
import xml.etree.ElementTree as ET
from urllib.parse import urlparse

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from baglayicilar import temel  # noqa: E402
from baglayicilar.temel import BaglayiciHatasi  # noqa: E402
import ortak  # noqa: E402

VARSAYILAN_URL = "https://www.nidazeytin.com/xmlexport/export.php?id=2&source=softtr"
IZINLI_HOSTLAR = {"www.nidazeytin.com", "nidazeytin.com"}
CIKTI_DIZINI = os.path.join(ortak.KOK, "veri", "nidazeytin")
DUSUK_STOK_ESIGI = temel.DUSUK_STOK_ESIGI
KISA_ACIKLAMA = 300
YEREL_KATALOG = "urunler.local.csv"
KATALOG_SUTUNLARI = ["sku", "urun_adi", "kategori", "hacim", "ambalaj", "birim_maliyet_tl", "ambalaj_maliyet_tl", "desi", "agirlik_kg",
                     "stok_adet", "min_stok", "kdv_orani", "barkod", "trendyol_kodu", "hepsiburada_kodu", "n11_kodu",
                     "pazarama_kodu", "pttavm_kodu", "amazon_asin", "ozon_kodu", "temu_kodu", "site_url", "site_fiyat_tl", "gorsel_url"]
_ETIKET = re.compile(r"<[^>]+>")


def xml_adresi():
    url = os.environ.get("NIDAZEYTIN_XML_URL", "").strip() or VARSAYILAN_URL
    p = urlparse(url)
    if p.scheme != "https" or p.hostname not in IZINLI_HOSTLAR:
        raise BaglayiciHatasi("NIDAZEYTIN_XML_URL yalnız https://nidazeytin.com adresi olabilir")
    return url


def xml_coz(ham, kok_etiket="Urunler"):
    """Güvenli XML çözümü: DOCTYPE/ENTITY bildirimi olan yanıt reddedilir. kok_etiket: ad alanı hariç beklenen kök (None: denetleme)."""
    bas = ham[:4096].lower()
    if b"<!doctype" in bas or b"<!entity" in ham.lower():
        raise BaglayiciHatasi("XML'de DOCTYPE/ENTITY bildirimi var: güvenlik nedeniyle reddedildi")
    try:
        kok = ET.fromstring(ham)
    except ET.ParseError as e:
        raise BaglayiciHatasi(f"XML çözülemedi: {e}") from e
    if kok_etiket and kok.tag.rsplit("}", 1)[-1] != kok_etiket:
        raise BaglayiciHatasi(f"beklenmeyen kök etiket: {kok.tag!r} ({kok_etiket} bekleniyordu)")
    return kok


def _t(u, ad):
    return (u.findtext(ad) or "").strip()


def _sayi(x):
    s = str(x or "").strip().replace(" ", "")
    if "," in s and "." in s:
        s = s.replace(",", "")
    elif "," in s:
        s = s.replace(",", ".")
    try:
        return float(s)
    except ValueError:
        return 0.0


def urun_sade(u):
    para = _t(u, "ParaBirimi").upper()
    fiyat, indirim = _sayi(_t(u, "Fiyat")), _sayi(_t(u, "Indirim"))
    stok = int(_sayi(_t(u, "Stok")))
    durum = _t(u, "Durum")
    gorseller = [(r.text or "").strip() for r in (u.find("Resimler") if u.find("Resimler") is not None else []) if (r.text or "").strip()]
    aciklama = html.unescape(_ETIKET.sub(" ", html.unescape(u.findtext("Aciklama") or "")))
    varyantlar = []
    for v in (u.find("Varyantlar") if u.find("Varyantlar") is not None else []):
        varyantlar.append({"ad": _t(v, "Name"), "deger": _t(v, "Value"), "barkod": _t(v, "VaryantBarcode"),
                           "stok": int(_sayi(_t(v, "Stok"))), "fiyat": _sayi(_t(v, "Price"))})
    return {
        "sku": _t(u, "Kod"), "barkod": _t(u, "Barkod"), "baslik": _t(u, "Baslik"), "kisa_tanim": _t(u, "KisaTanim"),
        "kategori": _t(u, "Kategori"), "marka": _t(u, "Marka"),
        "liste_fiyati": fiyat, "satis_fiyati": indirim if 0 < indirim <= fiyat or (indirim and not fiyat) else fiyat,
        "para_birimi": {"TL": "TRY", "TRL": "TRY"}.get(para, para) or None,
        "stok": stok, "kdv_orani": _sayi(_t(u, "Kdv")), "desi": _sayi(_t(u, "Desi")),
        "onayli": True, "satista": durum == "1", "arsivli": durum != "1", "durum": durum or None,   # stok 0 ama listeli: satışta sayılır (stok bulgusu çıkar)
        "gorsel_sayisi": len(gorseller), "gorsel": gorseller[0] if gorseller else None, "gorseller": gorseller,
        "aciklama_uzunluk": len(re.sub(r"\s+", " ", aciklama).strip()), "aciklama_metni": re.sub(r"\s+", " ", aciklama).strip()[:5000],
        "varyantlar": varyantlar,
    }


def urunleri_oku(kok):
    sonuc, gorulen = [], set()
    for u in kok.findall("Urun"):
        s = urun_sade(u)
        if not s["sku"] or s["sku"] in gorulen:
            continue
        gorulen.add(s["sku"])
        sonuc.append(s)
    if not sonuc:
        raise BaglayiciHatasi("XML'de ürün yok")
    return sonuc


def site_kalitesi(urunler):
    """Kodla: içerik/veri kalitesi bulguları (satışta olan ürünler üzerinden)."""
    aktif = [u for u in urunler if not u["arsivli"]]
    return {
        "urun": len(urunler), "aktif": len(aktif),
        "barkodsuz": [u["sku"] for u in aktif if not u["barkod"]],
        "gorselsiz": [u["sku"] for u in aktif if u["gorsel_sayisi"] == 0],
        "tek_gorsel": [u["sku"] for u in aktif if u["gorsel_sayisi"] == 1],
        "kisa_aciklama": [u["sku"] for u in aktif if u["aciklama_uzunluk"] < KISA_ACIKLAMA],
        "stok_sifir_aktif": [u["sku"] for u in aktif if u["stok"] == 0],
        "varyantli": [u["sku"] for u in aktif if u["varyantlar"]],
        "fiyatsiz": [u["sku"] for u in aktif if not u["liste_fiyati"]],
        "http_gorsel": [u["sku"] for u in aktif if any(g.startswith("http://") for g in u["gorseller"])],
        "not": "Ürün bağlantısı (URL) XML'de yok: Google Merchant beslemesi için site adresleri ayrıca gerekir.",
    }


def ozet_uret(urunler, simdi=None):
    o = temel.ozet_uret([], urunler, [], temel.katalog_oku(), lambda d: False, lambda d: False, simdi)
    o["bekleyen_soru"] = None
    o["kaynak"] = "nidazeytin.com xml dışa aktarımı"
    o["site_kalitesi"] = site_kalitesi(urunler)
    o["not"] += " Sitede sipariş verisi yok (xml yalnız ürün); fiyatın KDV dahil olduğu varsayıldı."
    return o


def calistir(istemci=None, dizin=None, katalog_yaz=False, katalog_dizin=None):
    dizin = dizin or CIKTI_DIZINI
    ist = istemci or temel.HttpIstemci(IZINLI_HOSTLAR, {"User-Agent": "AjanOfisi/1.0", "Accept": "application/xml,text/xml"})
    ham = ist.al_ham(xml_adresi(), {}, "xml")
    urunler = urunleri_oku(xml_coz(ham))
    yazilan = [temel.yaz("urunler.json", urunler, dizin), temel.yaz("siparisler.json", [], dizin),
               temel.yaz("ozet.json", ozet_uret(urunler), dizin)]
    katalog = None
    if katalog_yaz:
        katalog = katalog_birlestir(urunler, katalog_dizin)
    return yazilan, urunler, katalog


# ---------- katalog (urunler.local.csv) ----------

def _kucuk(metin):
    """Türkçe uyumlu küçük harf (İ -> i, I -> ı); str.lower() 'İ'yi birleşik noktalı harfe çevirir."""
    return metin.replace("İ", "i").replace("I", "ı").lower()


def _satir(u):
    return {"sku": u["sku"], "urun_adi": u["baslik"], "kategori": (_kucuk(u["kategori"].split(">")[0].strip()) if u["kategori"] else ""),
            "desi": f"{u['desi']:g}" if u["desi"] else "", "kdv_orani": f"{u['kdv_orani']:g}" if u["kdv_orani"] else "",
            "barkod": u["barkod"], "site_fiyat_tl": f"{u['satis_fiyati']:.2f}" if u["satis_fiyati"] else "",
            "gorsel_url": u["gorsel"] or ""}


def katalog_birlestir(urunler, dizin=None):
    """veri/urunler.local.csv: yeni SKU eklenir; mevcut satırda yalnız BOŞ hücreler (urun_adi, kategori, desi, kdv_orani, barkod,
    site_fiyat_tl, gorsel_url) doldurulur. Maliyet, ambalaj, stok_adet, min_stok ve el ile girilen hiçbir değer değiştirilmez."""
    dizin = dizin or os.path.join(ortak.KOK, "veri")
    yol = os.path.join(dizin, YEREL_KATALOG)
    mevcut, sutunlar = {}, list(KATALOG_SUTUNLARI)
    if os.path.isfile(yol):
        with open(yol, encoding="utf-8-sig", newline="") as f:
            okuyucu = csv.DictReader(f)
            sutunlar = list(okuyucu.fieldnames or sutunlar)
            for s in okuyucu:
                if s.get("sku"):
                    mevcut[s["sku"]] = s
    for ek in ("site_fiyat_tl", "gorsel_url"):
        if ek not in sutunlar:
            sutunlar.append(ek)
    doldurulabilir = ("urun_adi", "kategori", "desi", "kdv_orani", "barkod", "site_fiyat_tl", "gorsel_url")
    sayac = {"eklenen": 0, "guncellenen": 0, "degismeyen": 0}
    for u in urunler:
        yeni = _satir(u)
        if u["sku"] in mevcut:
            satir, degisti = mevcut[u["sku"]], False
            for k in doldurulabilir:
                if not (satir.get(k) or "").strip() and yeni.get(k):
                    satir[k], degisti = yeni[k], True
            sayac["guncellenen" if degisti else "degismeyen"] += 1
        else:
            mevcut[u["sku"]] = {k: yeni.get(k, "") for k in sutunlar}
            sayac["eklenen"] += 1
    os.makedirs(dizin, exist_ok=True)
    gecici = yol + ".tmp"
    with open(gecici, "w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=sutunlar, extrasaction="ignore")
        w.writeheader()
        for s in mevcut.values():
            w.writerow({k: s.get(k, "") for k in sutunlar})
    os.replace(gecici, yol)
    return {**sayac, "dosya": yol, "toplam": len(mevcut)}


def sema_goster(ist=None):
    ist = ist or temel.HttpIstemci(IZINLI_HOSTLAR, {"User-Agent": "AjanOfisi/1.0"})
    kok = xml_coz(ist.al_ham(xml_adresi(), {}, "xml"))
    etiketler = {}
    for u in kok.findall("Urun"):
        for c in u:
            etiketler[c.tag] = etiketler.get(c.tag, 0) + 1
    print(json.dumps({"kok": kok.tag, "urun": len(kok.findall("Urun")), "etiketler": etiketler}, ensure_ascii=False, indent=1))


def main():
    ap = argparse.ArgumentParser(description="nidazeytin.com ürün XML içe aktarıcısı")
    ap.add_argument("--katalog", action="store_true", help="veri/urunler.local.csv'yi site ürünleriyle doldur (maliyete dokunmaz)")
    ap.add_argument("--sema", action="store_true", help="yalnız etiket adları ve sayılar")
    a = ap.parse_args()
    try:
        if a.sema:
            return sema_goster()
        yazilan, urunler, katalog = calistir(katalog_yaz=a.katalog)
    except BaglayiciHatasi as e:
        raise SystemExit(f"Site XML: {e}")
    for y in yazilan:
        print("yazıldı:", os.path.relpath(y, ortak.KOK))
    k = site_kalitesi(urunler)
    print(f"{k['urun']} ürün · barkodsuz {len(k['barkodsuz'])} · görselsiz {len(k['gorselsiz'])} · tek görsel {len(k['tek_gorsel'])} · "
          f"kısa açıklama {len(k['kisa_aciklama'])} · stok 0 {len(k['stok_sifir_aktif'])}")
    if katalog:
        print(f"katalog: {os.path.relpath(katalog['dosya'], ortak.KOK)} · eklenen {katalog['eklenen']} · güncellenen {katalog['guncellenen']} · "
              f"değişmeyen {katalog['degismeyen']} (maliyet/stok/ambalaj dolduruldu MU: hayır, sen dolduracaksın)")


if __name__ == "__main__":
    main()
