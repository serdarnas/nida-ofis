#!/usr/bin/env python3
"""Trendyol Marketplace salt-okuma bağlayıcısı (yalnız stdlib).

python baglayicilar/trendyol.py                 # son 14 gün sipariş + ürün + bekleyen sorular
python baglayicilar/trendyol.py --gun 60        # 14 günlük dilimlerle geriye doğru
python baglayicilar/trendyol.py --sadece urun   # siparis | urun | soru | hepsi(varsayılan)

Güvenlik:
- Yalnız GET. Host beyaz listede (apigw.trendyol.com), yalnız https. Başka bir istek türü kodda yoktur.
- Kimlik bilgisi `.env`'den (`TRENDYOL_SATICI_ID`, `TRENDYOL_API_KEY`, `TRENDYOL_API_SECRET`) ortam
  değişkeni olarak gelir; hiçbir yere yazılmaz, loglanmaz, hata mesajına girmez.
- Müşteri adı/adres/telefon/e-posta/TCKN çıktıya KONMAZ (KVKK). Yalnız sipariş ve ürün düzeyi alanlar saklanır.

Çıktı (`veri/trendyol/`, git'e girmez): siparisler.json, urunler.json, sorular.json, ozet.json
Uç noktalar Trendyol geliştirici belgesine göre yazıldı; belge değişirse yalnız YOL_* sabitlerini düzelt.
"""
import argparse
import base64
import json
import os
import sys
import time
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from baglayicilar import temel  # noqa: E402
from baglayicilar.temel import BaglayiciHatasi, TR, sayi as _sayi  # noqa: E402,F401
import ortak  # noqa: E402

IZINLI_HOST = "apigw.trendyol.com"
TABAN = f"https://{IZINLI_HOST}"
YOL_SIPARIS = "/integration/order/sellers/{id}/orders"
YOL_URUN = "/integration/product/sellers/{id}/products"
YOL_SORU = "/integration/qna/sellers/{id}/questions/filter"

SAYFA_BOYUTU = 50
MAKS_SAYFA = 200            # tek uçta üst sınır (kaçak döngüye karşı)
IPTAL_DURUMLARI = {"Cancelled", "UnSupplied"}
IADE_DURUMLARI = {"Returned"}

CIKTI_DIZINI = os.path.join(ortak.VERI_DIZINI, "trendyol")
URUNLER_CSV = temel.URUNLER_CSV


def kimlik_oku():
    satici = os.environ.get("TRENDYOL_SATICI_ID", "").strip()
    anahtar = os.environ.get("TRENDYOL_API_KEY", "").strip()
    gizli = os.environ.get("TRENDYOL_API_SECRET", "").strip()
    eksik = [ad for ad, d in (("TRENDYOL_SATICI_ID", satici), ("TRENDYOL_API_KEY", anahtar),
                              ("TRENDYOL_API_SECRET", gizli)) if not d]
    if eksik:
        raise BaglayiciHatasi("eksik ortam değişkeni (.env): " + ", ".join(eksik))
    if not satici.isdigit():
        raise BaglayiciHatasi("TRENDYOL_SATICI_ID yalnız rakam olmalı")
    return satici, anahtar, gizli


class Istemci(temel.HttpIstemci):
    def __init__(self, satici, anahtar, gizli, http_al=None, uyku=time.sleep):
        self.satici = satici
        belirtec = base64.b64encode(f"{anahtar}:{gizli}".encode("utf-8")).decode("ascii")
        super().__init__({IZINLI_HOST}, {
            "Authorization": f"Basic {belirtec}",
            "User-Agent": f"{satici} - SelfIntegration",
            "Accept": "application/json",
        }, http_al, uyku)

    def al(self, yol, sorgu):
        return self.al_url(TABAN + yol.format(id=self.satici), sorgu, yol.split("/")[2])

    def sayfala(self, yol, sorgu):
        sayfa, sonuc = 0, []
        while sayfa < MAKS_SAYFA:
            veri = self.al(yol, {**sorgu, "page": sayfa, "size": SAYFA_BOYUTU})
            sonuc.extend(veri.get("content") or [])
            toplam = int(veri.get("totalPages") or 0)
            sayfa += 1
            if sayfa >= toplam:
                break
        return sonuc


# ---------- sadeleştirme (PII atılır) ----------

def _ms_to_iso(ms):
    if not isinstance(ms, (int, float)):
        return None
    return datetime.fromtimestamp(ms / 1000, TR).isoformat(timespec="seconds")


def _sayi(x):
    return float(x) if isinstance(x, (int, float)) else 0.0


def siparis_sade(paket):
    satirlar = []
    for s in paket.get("lines") or []:
        satirlar.append({
            "sku": s.get("merchantSku") or s.get("stockCode") or "",
            "barkod": s.get("barcode") or "",
            "urun": s.get("productName") or "",
            "adet": int(_sayi(s.get("quantity"))),
            "liste_fiyati": _sayi(s.get("price")),
            "indirim": _sayi(s.get("discount")),
            "tutar": _sayi(s.get("amount")),
            "komisyon_orani": s.get("commission"),
            "durum": s.get("orderLineItemStatusName") or paket.get("status"),
        })
    return {
        "siparis_no": paket.get("orderNumber"),
        "paket_id": paket.get("id"),
        "tarih": _ms_to_iso(paket.get("orderDate")),
        "durum": paket.get("status"),
        "brut_tutar": _sayi(paket.get("grossAmount")),
        "toplam_indirim": _sayi(paket.get("totalDiscount")),
        "odenen_tutar": _sayi(paket.get("totalPrice")),
        "kargo_firmasi": paket.get("cargoProviderName"),
        "desi": paket.get("cargoDeci"),
        "satirlar": satirlar,
    }


def urun_sade(u):
    return {
        "sku": u.get("stockCode") or "",
        "barkod": u.get("barcode") or "",
        "baslik": u.get("title") or "",
        "ana_urun_kodu": u.get("productMainId"),
        "stok": int(_sayi(u.get("quantity"))),
        "liste_fiyati": _sayi(u.get("listPrice")),
        "satis_fiyati": _sayi(u.get("salePrice")),
        "onayli": bool(u.get("approved")),
        "satista": bool(u.get("onSale")),
        "arsivli": bool(u.get("archived")),
        "marka": u.get("brand"),
        "kategori": u.get("categoryName"),
        "url": u.get("productUrl"),
    }


def soru_sade(q):
    return {
        "id": q.get("id"),
        "tarih": _ms_to_iso(q.get("creationDate")),
        "urun": q.get("productName"),
        "barkod": q.get("barcode"),
        "soru": (q.get("text") or "")[:600],
        "durum": q.get("status"),
    }


# ---------- özet (hesap kodla, model yalnız yorumlar) ----------

def katalog_oku(yol=None):
    return temel.katalog_oku(yol or URUNLER_CSV)


def ozet_uret(siparisler, urunler, sorular, katalog=None, simdi=None):
    return temel.ozet_uret(siparisler, urunler, sorular, katalog,
                           lambda d: d in IPTAL_DURUMLARI, lambda d: d in IADE_DURUMLARI, simdi)


# ---------- çekim ----------

def zaman_dilimleri(gun, simdi=None):
    return [(int(b.timestamp() * 1000), int(e.timestamp() * 1000)) for b, e in temel.zaman_dilimleri(gun, simdi)]


def siparisleri_cek(ist, gun):
    goruldu, sonuc = set(), []
    for bas, bit in zaman_dilimleri(gun):
        for p in ist.sayfala(YOL_SIPARIS, {"startDate": bas, "endDate": bit,
                                           "orderByField": "PackageLastModifiedDate",
                                           "orderByDirection": "DESC"}):
            kimlik = p.get("id") or p.get("orderNumber")
            if kimlik in goruldu:
                continue
            goruldu.add(kimlik)
            sonuc.append(siparis_sade(p))
    return sonuc


def urunleri_cek(ist):
    return [urun_sade(u) for u in ist.sayfala(YOL_URUN, {"approved": "true"})] + \
           [urun_sade(u) for u in ist.sayfala(YOL_URUN, {"approved": "false"})]


def sorulari_cek(ist):
    return [soru_sade(q) for q in ist.sayfala(YOL_SORU, {"status": "WAITING_FOR_ANSWER"})]


def yaz(ad, veri, dizin=None):
    return temel.yaz(ad, veri, dizin or CIKTI_DIZINI)


def calistir(ist, gun=14, sadece="hepsi", dizin=None, katalog=None):
    siparisler = siparisleri_cek(ist, gun) if sadece in ("hepsi", "siparis") else None
    urunler = urunleri_cek(ist) if sadece in ("hepsi", "urun") else None
    sorular = sorulari_cek(ist) if sadece in ("hepsi", "soru") else None
    yazilan = []
    for ad, veri in (("siparisler.json", siparisler), ("urunler.json", urunler), ("sorular.json", sorular)):
        if veri is not None:
            yazilan.append(yaz(ad, veri, dizin))
    if sadece == "hepsi":
        kat = katalog if katalog is not None else katalog_oku()
        yazilan.append(yaz("ozet.json", ozet_uret(siparisler, urunler, sorular, kat), dizin))
    return yazilan


def main():
    ap = argparse.ArgumentParser(description="Trendyol salt-okuma çekimi")
    ap.add_argument("--gun", type=int, default=14, help=f"kaç gün geriye (en çok {MAKS_GUN})")
    ap.add_argument("--sadece", choices=("hepsi", "siparis", "urun", "soru"), default="hepsi")
    a = ap.parse_args()
    try:
        satici, anahtar, gizli = kimlik_oku()
        yazilan = calistir(Istemci(satici, anahtar, gizli), a.gun, a.sadece)
    except BaglayiciHatasi as e:
        raise SystemExit(f"Trendyol: {e}")
    for y in yazilan:
        print("yazıldı:", os.path.relpath(y, ortak.KOK))


if __name__ == "__main__":
    main()
