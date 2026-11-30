#!/usr/bin/env python3
"""N11 Marketplace REST salt-okuma bağlayıcısı (yalnız stdlib).

python baglayicilar/n11.py                  # son 14 gün sipariş paketleri + ürünler
python baglayicilar/n11.py --gun 60
python baglayicilar/n11.py --sadece urun    # siparis | urun | hepsi(varsayılan)
python baglayicilar/n11.py --sema           # her uçtan 1 kayıt: yalnız ALAN ADLARI ve tipler (değer yok)

Uç noktalar developer.n11.com belgesine göre yazıldı (REST, 0 tabanlı sayfa):
- Sipariş paketleri: GET https://api.n11.com/rest/delivery/v1/shipmentPackages
  (startDate/endDate = epoch ms GMT+3; en çok 15 günlük aralık; size en çok 100)
- Ürünler: GET https://api.n11.com/ms/product-query (size en çok 250)
- Kimlik: `appKey` ve `appSecret` HEADER'ları (`.env`: N11_API_KEY, N11_API_SECRET)

Kapsam dışı (bilerek): ürün soru-cevap servisi SOAP'tır ve kimlik gövdede gider (POST). Bu bağlayıcı yalnız GET
yaptığı için soruları ÇEKMEZ; ozet.json'da `bekleyen_soru: null` ve `desteklenmeyen.soru` olarak görünür.
Müşteri soruları için N11 panelini kullan.

Güvenlik: yalnız GET, https, host `api.n11.com`; kimlik hiçbir yere yazılmaz/loglanmaz. Müşteri adı, adres
(billingAddress/shippingAddress), telefon, e-posta çıktıya KONMAZ: yalnız beyaz listedeki alanlar saklanır.

Çıktı (`veri/n11/`, git'e girmez): siparisler.json, urunler.json, ozet.json (şema diğer kanallarla aynı).
"""
import argparse
import os
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from baglayicilar import temel  # noqa: E402
from baglayicilar.temel import BaglayiciHatasi, ilk  # noqa: E402
from baglayicilar.hepsiburada import para, tam_sayi  # noqa: E402  (ortak sayı çözücüler)
import ortak  # noqa: E402

IZINLI_HOST = "api.n11.com"
URL_SIPARIS = f"https://{IZINLI_HOST}/rest/delivery/v1/shipmentPackages"
URL_URUN = f"https://{IZINLI_HOST}/ms/product-query"

SIPARIS_BOYUTU = 100
URUN_BOYUTU = 250
MAKS_SAYFA = 200
DILIM_GUN = 14              # belge: en çok 15 günlük aralık
CIKTI_DIZINI = os.path.join(ortak.KOK, "veri", "n11")
URUN_ONAYSIZ = {"InCatalogApproval", "CatalogRejected", "Prohibited", "InApproval", "Suspended"}
IPTAL_DURUMLARI = {"Cancelled", "UnSupplied"}
DESTEKLENMEYEN = {"soru": "N11 soru-cevap servisi SOAP (POST, kimlik gövdede); bağlayıcı yalnız GET yapar. Paneli kullan."}


def kimlik_oku():
    anahtar = os.environ.get("N11_API_KEY", "").strip()
    gizli = os.environ.get("N11_API_SECRET", "").strip()
    eksik = [ad for ad, d in (("N11_API_KEY", anahtar), ("N11_API_SECRET", gizli)) if not d]
    if eksik:
        raise BaglayiciHatasi("eksik ortam değişkeni (.env): " + ", ".join(eksik))
    return anahtar, gizli


class Istemci(temel.HttpIstemci):
    def __init__(self, anahtar, gizli, http_al=None, uyku=time.sleep):
        super().__init__({IZINLI_HOST}, {"appKey": anahtar, "appSecret": gizli, "Accept": "application/json"},
                         http_al, uyku)

    def al(self, url, sorgu, etiket):
        return self.al_url(url, sorgu, etiket)

    def sayfala(self, url, sorgu, etiket, boyut):
        sonuc = []
        for sayfa in range(MAKS_SAYFA):
            veri = self.al(url, {**sorgu, "page": sayfa, "size": boyut}, etiket)
            parca = veri.get("content") if isinstance(veri, dict) else None
            if not isinstance(parca, list) or not parca:
                break
            sonuc.extend(parca)
            toplam = veri.get("totalPages")
            if isinstance(toplam, int) and sayfa + 1 >= toplam:
                break
        return sonuc


def _ms_iso(ms):
    from datetime import datetime
    return datetime.fromtimestamp(ms / 1000, temel.TR).isoformat(timespec="seconds") \
        if isinstance(ms, (int, float)) and not isinstance(ms, bool) else None


# ---------- sadeleştirme (yalnız beyaz liste; PII atılır) ----------

def siparis_sade(p):
    durum = ilk(p, "shipmentPackageStatus", "status")
    satirlar = []
    for l in (p.get("lines") or []):
        adet = tam_sayi(l.get("quantity"))
        birim = para(l.get("price"))
        indirim = para(l.get("totalSellerDiscountPrice")) or \
            (para(l.get("sellerDiscount")) + para(l.get("sellerCouponDiscount")))
        net = para(l.get("sellerInvoiceAmount")) or max(birim * adet - indirim, 0.0)
        komisyon = ilk(l, "commissionRate")
        kampanya = para(l.get("sellerCampaignCommissionRate"))
        satirlar.append({
            "sku": l.get("stockCode") or "",
            "barkod": l.get("barcode") or "",
            "urun": l.get("productName") or "",
            "adet": adet,
            "liste_fiyati": birim,
            "indirim": indirim,
            "tutar": net,
            "komisyon_orani": (para(komisyon) - kampanya) if komisyon is not None else None,
            "durum": l.get("orderItemLineItemStatusName") or durum,
        })
    gecmis = [h.get("createdDate") for h in (p.get("packageHistories") or []) if isinstance(h, dict)
              and isinstance(h.get("createdDate"), (int, float))]
    toplam = para(p.get("totalAmount"))
    return {
        "siparis_no": p.get("orderNumber"),
        "paket_id": p.get("id"),
        "tarih": _ms_iso(min(gecmis)) if gecmis else _ms_iso(p.get("lastModifiedDate")),
        "durum": durum,
        "brut_tutar": toplam + para(p.get("totalDiscountAmount")) if toplam else sum(s["tutar"] for s in satirlar),
        "toplam_indirim": para(p.get("totalDiscountAmount")) or sum(s["indirim"] for s in satirlar),
        "odenen_tutar": toplam or sum(s["tutar"] for s in satirlar),
        "kargo_firmasi": p.get("cargoProviderName"),
        "desi": None,  # N11 paket yanıtında desi alanı belgelenmemiş
        "satirlar": satirlar,
    }


def urun_sade(u):
    durum = u.get("status")
    satis = u.get("saleStatus")
    red = u.get("rejectInfo")
    return {
        "sku": u.get("stockCode") or "",
        "barkod": u.get("barcode") or "",
        "baslik": u.get("title") or "",
        "ana_urun_kodu": u.get("productMainId"),
        "stok": tam_sayi(u.get("quantity")),
        "liste_fiyati": para(u.get("listPrice")),
        "satis_fiyati": para(u.get("salePrice")),
        "onayli": durum not in URUN_ONAYSIZ,
        "satista": durum == "Active" and satis == "On_Sale",
        "arsivli": durum == "Unlisted",
        "durum": durum,
        "satis_durumu": satis,
        "komisyon_orani": u.get("commissionRate"),
        "kdv_orani": u.get("vatRate"),
        "red_nedeni": str(red)[:300] if red else None,
    }


def iptal_mi(d):
    return d in IPTAL_DURUMLARI


def iade_mi(d):
    return isinstance(d, str) and any(k in d.lower() for k in ("return", "refund"))


def ozet_uret(siparisler, urunler, katalog=None, simdi=None):
    o = temel.ozet_uret(siparisler, urunler, [], katalog, iptal_mi, iade_mi, simdi)
    o["bekleyen_soru"] = None  # çekilmedi (SOAP); 0 ile karıştırma
    return o


# ---------- çekim ----------

def siparisleri_cek(ist, gun):
    goruldu, sonuc = set(), []
    for bas, bit in temel.zaman_dilimleri(gun, dilim_gun=DILIM_GUN):
        for p in ist.sayfala(URL_SIPARIS, {"startDate": int(bas.timestamp() * 1000),
                                           "endDate": int(bit.timestamp() * 1000),
                                           "orderByDirection": "DESC"}, "siparis", SIPARIS_BOYUTU):
            if not isinstance(p, dict):
                continue
            kimlik = p.get("id") or p.get("orderNumber")
            if kimlik in goruldu:
                continue
            goruldu.add(kimlik)
            sonuc.append(siparis_sade(p))
    return sonuc


def urunleri_cek(ist):
    return [urun_sade(u) for u in ist.sayfala(URL_URUN, {}, "urun", URUN_BOYUTU) if isinstance(u, dict)]


def calistir(ist, gun=14, sadece="hepsi", dizin=None, katalog=None):
    kaynaklar = {"siparis": ("siparisler.json", lambda: siparisleri_cek(ist, gun)),
                 "urun": ("urunler.json", lambda: urunleri_cek(ist))}
    return temel.calistir_kaynaklar(
        kaynaklar, sadece, dizin or CIKTI_DIZINI, katalog,
        lambda v, k: ozet_uret(v.get("siparis", []), v.get("urun", []), k),
        desteklenmeyen=DESTEKLENMEYEN)


def sema_goster(ist):
    liste = lambda v: v.get("content") if isinstance(v, dict) and isinstance(v.get("content"), list) else []  # noqa: E731
    temel.sema_yaz({
        "siparis": (lambda: ist.al(URL_SIPARIS, {"page": 0, "size": 1}, "siparis"), liste),
        "urun": (lambda: ist.al(URL_URUN, {"page": 0, "size": 1}, "urun"), liste),
    })


def main():
    ap = argparse.ArgumentParser(description="N11 salt-okuma çekimi")
    ap.add_argument("--gun", type=int, default=14, help=f"kaç gün geriye (en çok {temel.MAKS_GUN})")
    ap.add_argument("--sadece", choices=("hepsi", "siparis", "urun"), default="hepsi")
    ap.add_argument("--sema", action="store_true", help="yalnız alan adları/tipler (değer yok)")
    a = ap.parse_args()
    try:
        ist = Istemci(*kimlik_oku())
        if a.sema:
            return sema_goster(ist)
        yazilan, hatalar = calistir(ist, a.gun, a.sadece)
    except BaglayiciHatasi as e:
        raise SystemExit(f"N11: {e}")
    for y in yazilan:
        print("yazıldı:", os.path.relpath(y, ortak.KOK))
    for k, h in hatalar.items():
        print(f"UYARI {k}: {h}", file=sys.stderr)


if __name__ == "__main__":
    main()
