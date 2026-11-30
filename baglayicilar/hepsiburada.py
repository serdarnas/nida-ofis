#!/usr/bin/env python3
"""Hepsiburada Merchant (Marketplace entegrasyon) salt-okuma bağlayıcısı (yalnız stdlib).

python baglayicilar/hepsiburada.py                 # son 14 gün sipariş + listeleme (ürün/stok/fiyat) + bekleyen sorular
python baglayicilar/hepsiburada.py --gun 60
python baglayicilar/hepsiburada.py --sadece urun   # siparis | urun | soru | hepsi(varsayılan)
python baglayicilar/hepsiburada.py --sema          # her uçtan 1 kayıt çek, yalnız ALAN ADLARINI ve tiplerini yaz (değer yok)

Güvenlik: yalnız GET, https, host beyaz listesi; kimlik `.env`'den (HEPSIBURADA_MERCHANT_ID,
HEPSIBURADA_SERVIS_ANAHTARI, HEPSIBURADA_KULLANICI_ADI) gelir, hiçbir yere yazılmaz/loglanmaz. Müşteri adı,
adres, telefon, e-posta çıktıya KONMAZ: yalnız beyaz listedeki alanlar saklanır.

DİKKAT: Hepsiburada belgesi ve alan adları sürümler arasında değişebilir. Alan okumaları bu yüzden takma ad
toleranslıdır (`temel.ilk`); uç yolları `YOL_*` sabitleridir. Bir kaynak hata verirse diğerleri çalışmaya devam
eder, hata `ozet.json` içindeki `kaynak_hatalari` alanına yazılır. Gerçek yanıt şeklini görmek için `--sema`.

Çıktı (`veri/hepsiburada/`, git'e girmez): siparisler.json, urunler.json, sorular.json, ozet.json
(ozet.json şeması Trendyol ile aynıdır).
"""
import argparse
import base64
import os
import re
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from baglayicilar import temel  # noqa: E402
from baglayicilar.temel import BaglayiciHatasi, ilk, sayi  # noqa: E402
import ortak  # noqa: E402

HOST_OMS = "oms-external.hepsiburada.com"
HOST_LISTING = "listing-external.hepsiburada.com"
HOST_SORU = "api-asktoseller-merchant.hepsiburada.com"
IZINLI_HOSTLAR = {HOST_OMS, HOST_LISTING, HOST_SORU}

URL_SIPARIS = f"https://{HOST_OMS}/orders/merchantid/{{id}}"
URL_LISTELEME = f"https://{HOST_LISTING}/listings/merchantid/{{id}}"
URL_SORU = f"https://{HOST_SORU}/api/v1.0/issues"

SAYFA_BOYUTU = 50
MAKS_SAYFA = 200
DILIM_GUN = 7
CIKTI_DIZINI = os.path.join(ortak.KOK, "veri", "hepsiburada")
UUID_DESENI = re.compile(r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$")
LISTE_ANAHTARLARI = ("items", "listings", "orders", "content", "data", "issues", "result")


def kimlik_oku():
    magaza = os.environ.get("HEPSIBURADA_MERCHANT_ID", "").strip()
    anahtar = os.environ.get("HEPSIBURADA_SERVIS_ANAHTARI", "").strip()
    kullanici = os.environ.get("HEPSIBURADA_KULLANICI_ADI", "").strip()
    eksik = [ad for ad, d in (("HEPSIBURADA_MERCHANT_ID", magaza), ("HEPSIBURADA_SERVIS_ANAHTARI", anahtar),
                              ("HEPSIBURADA_KULLANICI_ADI", kullanici)) if not d]
    if eksik:
        raise BaglayiciHatasi("eksik ortam değişkeni (.env): " + ", ".join(eksik))
    if not UUID_DESENI.match(magaza):
        raise BaglayiciHatasi("HEPSIBURADA_MERCHANT_ID bir UUID olmalı (xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx)")
    return magaza, anahtar, kullanici


class Istemci(temel.HttpIstemci):
    def __init__(self, magaza, anahtar, kullanici, http_al=None, uyku=time.sleep):
        self.magaza = magaza
        belirtec = base64.b64encode(f"{magaza}:{anahtar}".encode("utf-8")).decode("ascii")
        super().__init__(IZINLI_HOSTLAR, {
            "Authorization": f"Basic {belirtec}",
            "User-Agent": kullanici,
            "Accept": "application/json",
        }, http_al, uyku)

    def al(self, url_sablon, sorgu, etiket):
        return self.al_url(url_sablon.format(id=self.magaza), sorgu, etiket)

    def sayfala(self, url_sablon, sorgu, etiket, boyut=SAYFA_BOYUTU):
        offset, sonuc = 0, []
        for _ in range(MAKS_SAYFA):
            veri = self.al(url_sablon, {**sorgu, "offset": offset, "limit": boyut}, etiket)
            parca = liste_cikar(veri)
            sonuc.extend(parca)
            offset += boyut
            toplam = veri.get("totalCount") if isinstance(veri, dict) else None
            if len(parca) < boyut or (isinstance(toplam, int) and offset >= toplam):
                break
        return sonuc


def liste_cikar(veri):
    """Yanıtın kayıt listesini bulur: ya doğrudan liste ya da bilinen anahtarlardan biri."""
    if isinstance(veri, list):
        return veri
    if isinstance(veri, dict):
        for k in LISTE_ANAHTARLARI:
            v = veri.get(k)
            if isinstance(v, list):
                return v
            if isinstance(v, dict):  # {"data": {"items": [...]}}
                alt = liste_cikar(v)
                if alt:
                    return alt
    return []


def para(x):
    """Tutar bazen sayı, bazen {"amount": .., "currency": ..}."""
    if isinstance(x, dict):
        x = ilk(x, "amount", "value")
    if isinstance(x, str):
        try:
            return float(x.replace(",", "."))
        except ValueError:
            return 0.0
    return sayi(x)


def tam_sayi(x):
    try:
        return int(float(x))
    except (TypeError, ValueError):
        return 0


# ---------- sadeleştirme (yalnız beyaz liste; PII atılır) ----------

def siparis_sade(o):
    durum = ilk(o, "status", "orderStatus")
    satirlar = []
    for l in (ilk(o, "items", "lineItems", "lines", "orderLines", varsayilan=[]) or []):
        adet = tam_sayi(ilk(l, "quantity", "adet", varsayilan=0))
        birim = para(ilk(l, "unitPrice", "price", "listingPrice"))
        toplam = para(ilk(l, "totalPrice", "lineTotal"))
        satirlar.append({
            "sku": ilk(l, "merchantSku", "merchantSKU", varsayilan=""),
            "barkod": ilk(l, "hepsiburadaSku", "sku", "listingId", varsayilan=""),
            "urun": ilk(l, "productName", "name", varsayilan=""),
            "adet": adet,
            "liste_fiyati": birim,
            "indirim": para(ilk(l, "discount", "totalDiscount")),
            "tutar": toplam or birim * adet,
            "komisyon": para(ilk(l, "commission", "commissionAmount")),
            "durum": ilk(l, "status", "lineItemStatus", varsayilan=durum),
        })
    toplam_tutar = para(ilk(o, "totalPrice", "grandTotal", "payableAmount"))
    return {
        "siparis_no": ilk(o, "orderNumber", "id"),
        "paket_id": ilk(o, "packageNumber", "packageId", "id"),
        "tarih": ilk(o, "orderDate", "createdDate", "createdAt"),
        "durum": durum,
        "brut_tutar": toplam_tutar or sum(s["tutar"] for s in satirlar),
        "toplam_indirim": sum(s["indirim"] for s in satirlar),
        "odenen_tutar": toplam_tutar or sum(s["tutar"] for s in satirlar),
        "kargo_firmasi": ilk(o, "cargoCompany", "cargoCompanyShortName", "cargoCompanyName"),
        "desi": ilk(o, "deci", "cargoDeci"),
        "satirlar": satirlar,
    }


def urun_sade(u):
    askida = bool(ilk(u, "isSuspended", "suspended", varsayilan=False))
    return {
        "sku": ilk(u, "merchantSku", "merchantSKU", varsayilan=""),
        "barkod": ilk(u, "hepsiburadaSku", "sku", varsayilan=""),
        "baslik": ilk(u, "productName", "title", "name", varsayilan=""),
        "stok": tam_sayi(ilk(u, "availableStock", "stock", "quantity", varsayilan=0)),
        "liste_fiyati": para(ilk(u, "listPrice", "price")),
        "satis_fiyati": para(ilk(u, "price", "salePrice")),
        "onayli": not askida and bool(ilk(u, "isApproved", "approved", varsayilan=True)),
        "satista": bool(ilk(u, "isSalable", "isSalableBySeller", "salable", varsayilan=True)) and not askida,
        "arsivli": bool(ilk(u, "isDeleted", "deleted", "isArchived", varsayilan=False)),
        "komisyon_orani": ilk(u, "commissionRate"),
        "kargoya_verme_suresi_gun": ilk(u, "dispatchTime"),
    }


def soru_sade(q):
    return {
        "id": ilk(q, "id", "issueNumber"),
        "tarih": ilk(q, "createdAt", "createdDate", "creationDate"),
        "urun": ilk(q, "productName", "listingName"),
        "barkod": ilk(q, "hepsiburadaSku", "sku"),
        "soru": str(ilk(q, "text", "question", "message", "content", "description", varsayilan=""))[:600],
        "durum": ilk(q, "status"),
    }


def iptal_mi(d):
    return isinstance(d, str) and "cancel" in d.lower()


def iade_mi(d):
    return isinstance(d, str) and any(k in d.lower() for k in ("return", "refund"))


def ozet_uret(siparisler, urunler, sorular, katalog=None, simdi=None):
    return temel.ozet_uret(siparisler, urunler, sorular, katalog, iptal_mi, iade_mi, simdi)


# ---------- çekim ----------

def siparisleri_cek(ist, gun):
    goruldu, sonuc = set(), []
    for bas, bit in temel.zaman_dilimleri(gun, dilim_gun=DILIM_GUN):
        for o in ist.sayfala(URL_SIPARIS, {"begindate": bas.strftime("%Y-%m-%d %H:%M"),
                                           "enddate": bit.strftime("%Y-%m-%d %H:%M")}, "siparis"):
            s = siparis_sade(o)
            kimlik = (s["siparis_no"], s["paket_id"])
            if kimlik in goruldu:
                continue
            goruldu.add(kimlik)
            sonuc.append(s)
    return sonuc


def urunleri_cek(ist):
    return [urun_sade(u) for u in ist.sayfala(URL_LISTELEME, {}, "listeleme")]


def sorulari_cek(ist):
    return [soru_sade(q) for q in ist.sayfala(URL_SORU, {"status": "open"}, "soru")]


def calistir(ist, gun=14, sadece="hepsi", dizin=None, katalog=None):
    dizin = dizin or CIKTI_DIZINI
    kaynaklar = {"siparis": ("siparisler.json", lambda: siparisleri_cek(ist, gun)),
                 "urun": ("urunler.json", lambda: urunleri_cek(ist)),
                 "soru": ("sorular.json", lambda: sorulari_cek(ist))}
    veriler, hatalar, yazilan = {}, {}, []
    for ad, (dosya, cek) in kaynaklar.items():
        if sadece not in ("hepsi", ad):
            continue
        try:
            veriler[ad] = cek()
        except BaglayiciHatasi as e:  # bir kaynak düşse de diğerleri yazılsın
            hatalar[ad] = str(e)
            continue
        yazilan.append(temel.yaz(dosya, veriler[ad], dizin))
    if sadece == "hepsi":
        kat = katalog if katalog is not None else temel.katalog_oku()
        ozet = ozet_uret(veriler.get("siparis", []), veriler.get("urun", []), veriler.get("soru", []), kat)
        ozet["kaynak_hatalari"] = hatalar
        eksik = sorted(set(kaynaklar) - set(veriler))
        if eksik:
            ozet["not"] += f" UYARI: {', '.join(eksik)} çekilemedi; ilgili sayılar eksik/0 görünür, kaynak_hatalari'na bak."
        yazilan.append(temel.yaz("ozet.json", ozet, dizin))
    if hatalar and not veriler:
        raise BaglayiciHatasi("hiçbir kaynak çekilemedi: " + "; ".join(hatalar.values()))
    return yazilan, hatalar


def sema_goster(ist):
    """Her uçtan 1 kayıt: yalnız alan adları ve tipler. Canlı yanıt şeklini PII görmeden doğrulamak için."""
    import json
    sonuc = {}
    for ad, url, sorgu in (("siparis", URL_SIPARIS, {"offset": 0, "limit": 1}),
                           ("listeleme", URL_LISTELEME, {"offset": 0, "limit": 1}),
                           ("soru", URL_SORU, {"offset": 0, "limit": 1, "status": "open"})):
        try:
            veri = ist.al(url, sorgu, ad)
            kayit = liste_cikar(veri)
            sonuc[ad] = {"sarmal_anahtarlar": sorted(veri) if isinstance(veri, dict) else "liste",
                         "kayit_sayisi": len(kayit), "ilk_kayit": temel.sema_cikar(kayit[0]) if kayit else None}
        except BaglayiciHatasi as e:
            sonuc[ad] = {"hata": str(e)}
    print(json.dumps(sonuc, ensure_ascii=False, indent=1))


def main():
    ap = argparse.ArgumentParser(description="Hepsiburada salt-okuma çekimi")
    ap.add_argument("--gun", type=int, default=14, help=f"kaç gün geriye (en çok {temel.MAKS_GUN})")
    ap.add_argument("--sadece", choices=("hepsi", "siparis", "urun", "soru"), default="hepsi")
    ap.add_argument("--sema", action="store_true", help="yalnız alan adları/tipler (değer yok)")
    a = ap.parse_args()
    try:
        ist = Istemci(*kimlik_oku())
        if a.sema:
            return sema_goster(ist)
        yazilan, hatalar = calistir(ist, a.gun, a.sadece)
    except BaglayiciHatasi as e:
        raise SystemExit(f"Hepsiburada: {e}")
    for y in yazilan:
        print("yazıldı:", os.path.relpath(y, ortak.KOK))
    for k, h in hatalar.items():
        print(f"UYARI {k}: {h}", file=sys.stderr)


if __name__ == "__main__":
    main()
