#!/usr/bin/env python3
"""Güncelleme paketi (Faz 21): analiz bulgularından pazaryeri paneline yüklenecek ÖNERİ dosyaları (CSV). Yalnız stdlib, ağ/model YOK.

Sistem canlı mağazaya yazmaz: bu dosyaları siz pazaryeri panelinin toplu güncelleme ekranına yükler ya da elle uygularsınız.
- `stok_<kanal>.csv`: kanalın stoğu ana stoktan fazla olan (stoksuz satış riski) ve ana stok varken kanalda tükenmiş ürünler.
  `en_fazla_stok` = ana stok (ÜST SINIR). Kanallar arası paylaşım hesaba katılmaz: aynı ürün birden çok kanalda satılıyorsa toplam
  ana stoğu aşmayacak şekilde bölüştürmek sizin kararınızdır. Ana stoğu boş ürün için satır üretilmez (tahmin yok).
- `fiyat_<kanal>.csv`: hedef marjın altında fiyatlanan ürünler (`hedef_fiyat` = komisyon, kargo, maliyet, KDV ve hedef marjdan
  kodla hesaplanır; eksik veri varsa hesaplanmaz ve satır çıkmaz).
CSV: UTF-8 BOM, ayırıcı `;` (Türkçe Excel). `python paket.py` özet basar; dosyalar `GET /api/paket/indir` ile indirilir.
"""
import csv
import io
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from baglayicilar import analiz  # noqa: E402

STOK_KOLON = ("sku", "urun", "kanal_stogu", "ana_stok", "en_fazla_stok", "neden")
FIYAT_KOLON = ("sku", "urun", "mevcut_fiyat_tl", "hedef_fiyat_tl", "fark_tl", "net_marj_orani", "durum")
NEDEN = {"kanal_stogu_ana_stoktan_fazla": "Kanal ana stoktan fazla gösteriyor (stoksuz satış riski)",
         "kanalda_tukenmis_ana_stok_var": "Kanalda stok 0 ama ana stokta ürün var (kayıp satış)",
         "ana_stok_min_altinda_kanal_satista": "Ana stok minimum eşiğin altında, kanalda satışta"}


def hazirla(veri_kok=None, katalog_yolu=None, ayar=None):
    """{"stok": {kanal: [satır]}, "fiyat": {kanal: [satır]}, "eksik": {...}} döner; veri yoksa BaglayiciHatasi."""
    ayar = ayar or analiz.ayar_yukle()
    katalog = analiz.katalog_oku(katalog_yolu)
    kanallar = analiz.kanal_verisi(veri_kok)
    if not kanallar:
        raise analiz.BaglayiciHatasi("hiçbir kanalın urunler.json dosyası yok: önce Bağlantılar'dan veri çekin")
    ad = lambda sku: next((v for k in ("urun_adi", "urun", "baslik") for v in [(katalog.get(sku) or {}).get(k)] if v), "")  # noqa: E731
    stok_bulgu, ana_stok_eksik = analiz.stok_senkron(katalog, kanallar)
    stok = {}
    for b in stok_bulgu:
        stok.setdefault(b["kanal"], []).append({"sku": b["sku"], "urun": ad(b["sku"]), "kanal_stogu": b["kanal_stok"], "ana_stok": b["ana_stok"],
                                                "en_fazla_stok": b["ana_stok"], "neden": NEDEN.get(b["tur"], b["tur"])})
    fiyat = {}
    for s in analiz.marj_analizi(katalog, kanallar, ayar):
        if s.get("hedef_fiyat") and s.get("fiyat") and s["fiyat"] < s["hedef_fiyat"]:
            fiyat.setdefault(s["kanal"], []).append({"sku": s["sku"], "urun": ad(s["sku"]), "mevcut_fiyat_tl": round(s["fiyat"], 2),
                                                     "hedef_fiyat_tl": round(s["hedef_fiyat"], 2), "fark_tl": round(s["hedef_fiyat"] - s["fiyat"], 2),
                                                     "net_marj_orani": s.get("net_marj_orani"), "durum": s.get("durum")})
    for liste in list(stok.values()) + list(fiyat.values()):
        liste.sort(key=lambda r: (r["sku"], r.get("neden", "")))
    return {"stok": stok, "fiyat": fiyat, "eksik": {"ana_stok_bos_sku": ana_stok_eksik},
            "not": "Öneridir: stok ve fiyatı pazaryerinde siz uygularsınız; sistem canlı mağazaya yazmaz."}


def ozet(paket):
    return {t: {k: len(v) for k, v in paket[t].items()} for t in ("stok", "fiyat")} | {"eksik": {k: len(v) for k, v in paket["eksik"].items()}}


def _hucre(v):
    if isinstance(v, str) and v[:1] in ("=", "+", "-", "@"):      # CSV/Excel formül enjeksiyonuna karşı (ürün adları dış veridir)
        return "'" + v
    return "" if v is None else v


def csv_uret(tur, kanal, paket):
    """CSV baytları (UTF-8 BOM, ';'). Bilinmeyen tür/kanal ya da boş liste için None."""
    kolon = {"stok": STOK_KOLON, "fiyat": FIYAT_KOLON}.get(tur)
    satirlar = (paket.get(tur) or {}).get(kanal) if kolon else None
    if not satirlar:
        return None
    g = io.StringIO(newline="")
    w = csv.writer(g, delimiter=";", lineterminator="\r\n")
    w.writerow(kolon)
    for r in satirlar:
        w.writerow([_hucre(r.get(k)) for k in kolon])
    return ("\ufeff" + g.getvalue()).encode("utf-8")


def main():
    try:
        p = hazirla()
    except analiz.BaglayiciHatasi as e:
        raise SystemExit(f"Paket: {e}")
    o = ozet(p)
    print("Stok önerisi (kanal: satır):", o["stok"] or "yok")
    print("Fiyat önerisi (kanal: satır):", o["fiyat"] or "yok")
    print("Ana stoğu boş ürün:", o["eksik"]["ana_stok_bos_sku"])


if __name__ == "__main__":
    main()
