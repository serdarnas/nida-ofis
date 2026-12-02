#!/usr/bin/env python3
"""Pazarama İş Ortağım salt-okuma bağlayıcısı (yalnız stdlib).

python baglayicilar/pazarama.py                 # son 14 gün siparişler + ürünler
python baglayicilar/pazarama.py --gun 60
python baglayicilar/pazarama.py --sadece urun   # siparis | urun | hepsi(varsayılan)
python baglayicilar/pazarama.py --sema          # her uçtan 1 kayıt: yalnız ALAN ADLARI ve tipler (değer yok)

!!! DOĞRULANMAMIŞ !!!  Pazarama'nın resmi API belgesine (isortagimapi.pazarama.com) otomatik erişilemedi
(404/403); uç yolları, token akışı ve alan adları üçüncü taraf kaynaklara ve hatırlamaya dayanır. Bu yüzden:
- Yollar tek yerde sabit (`URL_*`), alan okumaları takma ad toleranslıdır (`temel.ilk`).
- İlk çalıştırmada `--sema` ile gerçek yanıt şeklini gör, gerekirse bu dosyayı düzelt.
- Bir kaynak hata verirse diğerleri yazılır; hata ozet.json -> `kaynak_hatalari`.

Kimlik: OAuth2 client-credentials. `.env`: PAZARAMA_CLIENT_ID, PAZARAMA_CLIENT_SECRET (panel: Hesap Bilgileri >
Entegrasyon Bilgileri). Token ~1 saat geçerlidir, bellekte tutulur, yazılmaz/loglanmaz.

Güvenlik: mağazayı değiştiren hiçbir uç yok. POST yalnız iki sabit uca izinli (kodda beyaz liste):
token alma ve sipariş LİSTELEME sorgusu (Pazarama bunu POST ile sunar; salt-okurdur). Müşteri adı/adres/telefon/
e-posta çıktıya KONMAZ (yalnız beyaz liste alanlar). Soru-cevap için bilinen bir uç yok: `bekleyen_soru: null`.

Çıktı (`veri/pazarama/`, git'e girmez): siparisler.json, urunler.json, ozet.json (şema diğer kanallarla aynı).
"""
import argparse
import json
import os
import sys
import time
import urllib.parse
from base64 import b64encode

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from baglayicilar import temel  # noqa: E402
from baglayicilar.temel import BaglayiciHatasi, ilk  # noqa: E402
from baglayicilar.hepsiburada import para, tam_sayi, liste_cikar  # noqa: E402  (ortak çözücüler)
import ortak  # noqa: E402

HOST_API = "isortagimapi.pazarama.com"
HOST_TOKEN = "isortagimgiris.pazarama.com"
URL_TOKEN = f"https://{HOST_TOKEN}/connect/token"
URL_URUN = f"https://{HOST_API}/product/products"
URL_SIPARIS = f"https://{HOST_API}/order/getOrdersForApi"       # POST, ama salt-okuma sorgusu
IZINLI_POST = {(HOST_TOKEN, "/connect/token"), (HOST_API, "/order/getOrdersForApi")}
SCOPE = "merchantgatewayapi.fullaccess"

SAYFA_BOYUTU = 100
MAKS_SAYFA = 200
DILIM_GUN = 7
TOKEN_PAYI_SN = 60
CIKTI_DIZINI = os.path.join(ortak.VERI_DIZINI, "pazarama")
DESTEKLENMEYEN = {"soru": "Pazarama için bilinen bir soru-cevap uç noktası doğrulanmadı; panelden kontrol et."}


def kimlik_oku():
    kimlik = os.environ.get("PAZARAMA_CLIENT_ID", "").strip()
    gizli = os.environ.get("PAZARAMA_CLIENT_SECRET", "").strip()
    eksik = [ad for ad, d in (("PAZARAMA_CLIENT_ID", kimlik), ("PAZARAMA_CLIENT_SECRET", gizli)) if not d]
    if eksik:
        raise BaglayiciHatasi("eksik ortam değişkeni (.env): " + ", ".join(eksik))
    return kimlik, gizli


class Istemci(temel.HttpIstemci):
    def __init__(self, istemci_id, gizli, http_al=None, uyku=time.sleep, saat=time.time):
        super().__init__({HOST_API, HOST_TOKEN}, {"Accept": "application/json"}, http_al, uyku,
                         izinli_post=IZINLI_POST)
        self._kimlik = b64encode(f"{istemci_id}:{gizli}".encode("utf-8")).decode("ascii")
        self._saat = saat
        self._bitis = 0.0

    def _token_yenile(self):
        govde = urllib.parse.urlencode({"grant_type": "client_credentials", "scope": SCOPE}).encode("ascii")
        yanit = self.post_url(URL_TOKEN, govde, "application/x-www-form-urlencoded", "token",
                              basliklar={"Authorization": f"Basic {self._kimlik}", "Accept": "application/json"})
        # Bazı sarmalayıcılar {"data": {...}} döner; ikisini de karşıla.
        kok = yanit.get("data") if isinstance(yanit.get("data"), dict) else yanit
        belirtec = kok.get("access_token") or kok.get("accessToken")
        if not belirtec:
            raise BaglayiciHatasi("token: yanıtta access_token yok")
        self._basliklar["Authorization"] = f"Bearer {belirtec}"
        omur = kok.get("expires_in") or kok.get("expiresIn") or 3600
        self._bitis = self._saat() + max(int(omur) - TOKEN_PAYI_SN, 30)

    def _hazirla(self):
        if self._saat() >= self._bitis:
            self._token_yenile()

    def al(self, url, sorgu, etiket):
        self._hazirla()
        return self.al_url(url, sorgu, etiket)

    def sorgu_post(self, url, govde, etiket):
        self._hazirla()
        return self.post_url(url, json.dumps(govde).encode("utf-8"), "application/json", etiket)


def kayitlar(veri):
    """Pazarama yanıtı genelde {"data": [...], "success": true, ...}; success=false ise hata."""
    if isinstance(veri, dict) and veri.get("success") is False:
        raise BaglayiciHatasi("pazarama: success=false (" + str(ilk(veri, "userMessage", "message", varsayilan=""))[:200] + ")")
    return liste_cikar(veri)


# ---------- sadeleştirme (yalnız beyaz liste; PII atılır) ----------

def _durum(x):
    return None if x is None else str(x)


def siparis_sade(o):
    durum = _durum(ilk(o, "orderStatus", "status", "orderStatusName"))
    satirlar = []
    for l in (ilk(o, "orderItems", "items", "lines", varsayilan=[]) or []):
        adet = tam_sayi(ilk(l, "quantity", "adet", varsayilan=0))
        birim = para(ilk(l, "listPrice", "salePrice", "price"))
        satis = para(ilk(l, "salePrice", "price"))
        toplam = para(ilk(l, "totalPrice", "total", "lineTotal"))
        satirlar.append({
            "sku": ilk(l, "productCode", "code", "stockCode", varsayilan=""),
            "barkod": ilk(l, "barcode", "productId", varsayilan=""),
            "urun": ilk(l, "productName", "name", varsayilan=""),
            "adet": adet,
            "liste_fiyati": birim,
            "indirim": max(birim - satis, 0.0) * adet if satis else 0.0,
            "tutar": toplam or satis * adet,
            "komisyon_orani": ilk(l, "commissionRate", "commission"),
            "durum": _durum(ilk(l, "orderItemStatus", "status", "orderItemStatusName", varsayilan=durum)),
        })
    toplam = para(ilk(o, "totalPrice", "orderTotal", "totalAmount", "payableAmount"))
    return {
        "siparis_no": ilk(o, "orderNumber", "orderId", "id"),
        "paket_id": ilk(o, "orderId", "id", "orderNumber"),
        "tarih": ilk(o, "orderDate", "createdDate", "createdAt"),
        "durum": durum,
        "brut_tutar": toplam or sum(s["tutar"] for s in satirlar),
        "toplam_indirim": sum(s["indirim"] for s in satirlar),
        "odenen_tutar": toplam or sum(s["tutar"] for s in satirlar),
        "kargo_firmasi": ilk(o, "cargoCompany", "cargoCompanyName", "shipmentCompany"),
        "desi": ilk(o, "deci", "desi"),
        "satirlar": satirlar,
    }


def urun_sade(u):
    return {
        "sku": ilk(u, "code", "stockCode", "productCode", varsayilan=""),
        "barkod": ilk(u, "barcode", "groupCode", varsayilan=""),
        "baslik": ilk(u, "displayName", "name", "title", varsayilan=""),
        "stok": tam_sayi(ilk(u, "stockCount", "stock", "quantity", varsayilan=0)),
        "liste_fiyati": para(ilk(u, "listPrice", "price")),
        "satis_fiyati": para(ilk(u, "salePrice", "price")),
        "onayli": bool(ilk(u, "approved", "isApproved", varsayilan=True)),
        "satista": bool(ilk(u, "isActive", "active", "isSalable", varsayilan=True)),
        "arsivli": bool(ilk(u, "isDeleted", "deleted", varsayilan=False)),
        "durum": _durum(ilk(u, "state", "status")),
        "marka": ilk(u, "brandName"),
        "kdv_orani": ilk(u, "vatRate"),
    }


def iptal_mi(d):
    return isinstance(d, str) and any(k in d.lower() for k in ("cancel", "iptal"))


def iade_mi(d):
    return isinstance(d, str) and any(k in d.lower() for k in ("return", "refund", "iade"))


def ozet_uret(siparisler, urunler, katalog=None, simdi=None):
    o = temel.ozet_uret(siparisler, urunler, [], katalog, iptal_mi, iade_mi, simdi)
    o["bekleyen_soru"] = None
    sayisal = sorted({p["durum"] for p in siparisler if p["durum"] and p["durum"].isdigit()})
    if sayisal:
        o["not"] += (" UYARI: sipariş durumları sayısal kod (" + ", ".join(sayisal) + "); iptal/iade ayrımı yapılamadı, "
                     "iptal oranına güvenme. Kod anlamlarını Pazarama belgesinden doğrulayıp iptal_mi/iade_mi'ye ekle.")
    return o


# ---------- çekim ----------

def siparisleri_cek(ist, gun):
    goruldu, sonuc = set(), []
    for bas, bit in temel.zaman_dilimleri(gun, dilim_gun=DILIM_GUN):
        for sayfa in range(1, MAKS_SAYFA + 1):
            veri = ist.sorgu_post(URL_SIPARIS, {"pageNumber": sayfa, "pageSize": SAYFA_BOYUTU,
                                                "startDate": bas.strftime("%Y-%m-%dT%H:%M:%S"),
                                                "endDate": bit.strftime("%Y-%m-%dT%H:%M:%S")}, "siparis")
            parca = kayitlar(veri)
            for o in parca:
                if not isinstance(o, dict):
                    continue
                s = siparis_sade(o)
                kimlik = (s["siparis_no"], s["paket_id"])
                if kimlik in goruldu:
                    continue
                goruldu.add(kimlik)
                sonuc.append(s)
            if len(parca) < SAYFA_BOYUTU:
                break
    return sonuc


def urunleri_cek(ist):
    sonuc = []
    for sayfa in range(1, MAKS_SAYFA + 1):
        veri = ist.al(URL_URUN, {"Page": sayfa, "Size": SAYFA_BOYUTU}, "urun")
        parca = kayitlar(veri)
        sonuc.extend(urun_sade(u) for u in parca if isinstance(u, dict))
        if len(parca) < SAYFA_BOYUTU:
            break
    return sonuc


def calistir(ist, gun=14, sadece="hepsi", dizin=None, katalog=None):
    kaynaklar = {"siparis": ("siparisler.json", lambda: siparisleri_cek(ist, gun)),
                 "urun": ("urunler.json", lambda: urunleri_cek(ist))}
    return temel.calistir_kaynaklar(
        kaynaklar, sadece, dizin or CIKTI_DIZINI, katalog,
        lambda v, k: ozet_uret(v.get("siparis", []), v.get("urun", []), k),
        desteklenmeyen=DESTEKLENMEYEN)


def sema_goster(ist):
    from datetime import datetime, timedelta
    simdi = datetime.now(temel.TR)
    govde = {"pageNumber": 1, "pageSize": 1,
             "startDate": (simdi - timedelta(days=DILIM_GUN)).strftime("%Y-%m-%dT%H:%M:%S"),
             "endDate": simdi.strftime("%Y-%m-%dT%H:%M:%S")}
    temel.sema_yaz({
        "siparis": (lambda: ist.sorgu_post(URL_SIPARIS, govde, "siparis"), liste_cikar),
        "urun": (lambda: ist.al(URL_URUN, {"Page": 1, "Size": 1}, "urun"), liste_cikar),
    })


def main():
    ap = argparse.ArgumentParser(description="Pazarama salt-okuma çekimi")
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
        raise SystemExit(f"Pazarama: {e}")
    for y in yazilan:
        print("yazıldı:", os.path.relpath(y, ortak.KOK))
    for k, h in hatalar.items():
        print(f"UYARI {k}: {h}", file=sys.stderr)


if __name__ == "__main__":
    main()
