#!/usr/bin/env python3
"""Amazon.com.tr (Selling Partner API) salt-okuma bağlayıcısı (yalnız stdlib).

python baglayicilar/amazon.py                  # son 14 gün siparişler (+kalemler) + listeleme (SKU/fiyat/stok)
python baglayicilar/amazon.py --gun 30
python baglayicilar/amazon.py --sadece urun    # siparis | urun | hepsi(varsayılan)
python baglayicilar/amazon.py --sema           # her uçtan 1 kayıt: yalnız ALAN ADLARI ve tipler (değer yok)

Doğrulama durumu:
- Türkiye pazar yeri kimliği `A33AVAJ2PDY3EV` resmi SP-API "Marketplace IDs" belgesinden doğrulandı
  (hafızadaki bir değerin yanlış olduğu bu arama sırasında yakalandı). `AMAZON_SP_MARKETPLACE_ID` ile ezilebilir.
- Uç yolları ve parametre adları (Orders v0, Listings Items 2021-08-01, LWA token) bilinen SP-API sözleşmesine göredir
  ama resmi belge sayfaları otomatik okunamadı (yönlendirme sorunu): ilk çalıştırmada `--sema` ile yanıt şeklini doğrula.
- Amazon yeni bir Orders API (2026-01-01, searchOrders) yayımladı. Bu bağlayıcı v0 kullanır; v0 yanıt vermezse
  (404/410) `URL_SIPARIS` yeni uca taşınmalı.

Kimlik: LWA (Login with Amazon) refresh-token akışı. `.env`: AMAZON_SP_CLIENT_ID, AMAZON_SP_CLIENT_SECRET,
AMAZON_SP_REFRESH_TOKEN, AMAZON_TR_SELLER_ID. Erişim belirteci ~1 saat geçerlidir, bellekte tutulur. İstekler yalnız
`x-amz-access-token` başlığıyla gider (AWS SigV4 imzası artık gerekmiyor). Uygulamana yalnız OKUMA rolleri
(Siparişler/Envanter-Listeleme) ver; kısıtlı veri (alıcı adı/adres) rolü verme: yanıtlarda zaten PII gelmez.

Güvenlik: mağazayı değiştiren hiçbir uç yok. POST yalnız tek sabit uca izinli: LWA token alma. Müşteri verisi çıktıya
KONMAZ (beyaz liste alanlar). Soru-cevap için Amazon API'si yok: `bekleyen_soru: null`.

Çıktı (`veri/amazon/`, git'e girmez): siparisler.json, urunler.json, ozet.json (şema diğer kanallarla aynı).
"""
import argparse
import os
import sys
import time
import urllib.parse
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from baglayicilar import temel  # noqa: E402
from baglayicilar.temel import BaglayiciHatasi, ilk, sayi  # noqa: E402
import ortak  # noqa: E402

HOST_API = "sellingpartnerapi-eu.amazon.com"   # Türkiye EU bölgesindedir
HOST_TOKEN = "api.amazon.com"
URL_TOKEN = f"https://{HOST_TOKEN}/auth/o2/token"
URL_SIPARIS = f"https://{HOST_API}/orders/v0/orders"
URL_KALEMLER = f"https://{HOST_API}/orders/v0/orders/{{id}}/orderItems"
URL_LISTELEME = f"https://{HOST_API}/listings/2021-08-01/items/{{satici}}"
IZINLI_POST = {(HOST_TOKEN, "/auth/o2/token")}
VARSAYILAN_PAZAR = "A33AVAJ2PDY3EV"   # Amazon.com.tr
PARA_BIRIMI = "TRY"

SIPARIS_SAYFA = 100
LISTELEME_SAYFA = 20            # searchListingsItems üst sınırı
MAKS_SAYFA = 100
MAKS_KALEMLI_SIPARIS = 500       # getOrderItems N+1 olduğu için üst sınır
KALEM_ARASI_SN = 0.6             # getOrderItems ~0,5 istek/sn
TOKEN_PAYI_SN = 60
CIKTI_DIZINI = os.path.join(ortak.VERI_DIZINI, "amazon")
DESTEKLENMEYEN = {"soru": "Amazon'un müşteri sorusu API'si yok; Seller Central'dan kontrol et."}


def kimlik_oku():
    degerler = {
        "AMAZON_SP_CLIENT_ID": os.environ.get("AMAZON_SP_CLIENT_ID", "").strip(),
        "AMAZON_SP_CLIENT_SECRET": os.environ.get("AMAZON_SP_CLIENT_SECRET", "").strip(),
        "AMAZON_SP_REFRESH_TOKEN": os.environ.get("AMAZON_SP_REFRESH_TOKEN", "").strip(),
        "AMAZON_TR_SELLER_ID": os.environ.get("AMAZON_TR_SELLER_ID", "").strip(),
    }
    eksik = [k for k, v in degerler.items() if not v]
    if eksik:
        raise BaglayiciHatasi("eksik ortam değişkeni (.env): " + ", ".join(eksik))
    pazar = os.environ.get("AMAZON_SP_MARKETPLACE_ID", "").strip() or VARSAYILAN_PAZAR
    return (degerler["AMAZON_SP_CLIENT_ID"], degerler["AMAZON_SP_CLIENT_SECRET"],
            degerler["AMAZON_SP_REFRESH_TOKEN"], degerler["AMAZON_TR_SELLER_ID"], pazar)


class Istemci(temel.HttpIstemci):
    def __init__(self, client_id, client_secret, refresh_token, satici, pazar=VARSAYILAN_PAZAR,
                 http_al=None, uyku=time.sleep, saat=time.time):
        super().__init__({HOST_API, HOST_TOKEN}, {"User-Agent": "AjanOfisi/1.0 (Language=Python)",
                                                  "Accept": "application/json"},
                         http_al, uyku, izinli_post=IZINLI_POST)
        self._lwa = (client_id, client_secret, refresh_token)
        self.satici, self.pazar = satici, pazar
        self._saat, self._bitis, self._bekle = saat, 0.0, uyku

    def _token_yenile(self):
        cid, gizli, yenileme = self._lwa
        govde = urllib.parse.urlencode({"grant_type": "refresh_token", "refresh_token": yenileme,
                                        "client_id": cid, "client_secret": gizli}).encode("utf-8")
        yanit = self.post_url(URL_TOKEN, govde, "application/x-www-form-urlencoded", "token",
                              basliklar={"Accept": "application/json"})
        belirtec = yanit.get("access_token") if isinstance(yanit, dict) else None
        if not belirtec:
            raise BaglayiciHatasi("token: yanıtta access_token yok")
        self._basliklar["x-amz-access-token"] = belirtec
        self._bitis = self._saat() + max(int(yanit.get("expires_in") or 3600) - TOKEN_PAYI_SN, 30)

    def al(self, url, sorgu, etiket):
        if self._saat() >= self._bitis:
            self._token_yenile()
        return self.al_url(url, sorgu, etiket)

    def bekle(self, sn):
        self._bekle(sn)


def amt(x):
    """{"CurrencyCode": "TRY", "Amount": "125.50"} -> 125.5"""
    if isinstance(x, dict):  # Orders API "Amount", Listings API "amount"
        x = ilk(x, "Amount", "amount")
    try:
        return float(x)
    except (TypeError, ValueError):
        return 0.0


def para_birimi(x):
    return x.get("CurrencyCode") if isinstance(x, dict) else None


# ---------- sadeleştirme (yalnız beyaz liste; PII atılır) ----------

def siparis_sade(o, kalemler):
    durum = o.get("OrderStatus")
    satirlar = []
    for k in kalemler or []:
        adet = int(sayi(k.get("QuantityOrdered")))
        brut = amt(k.get("ItemPrice"))
        indirim = amt(k.get("PromotionDiscount"))
        satirlar.append({
            "sku": k.get("SellerSKU") or "",
            "barkod": k.get("ASIN") or "",
            "urun": k.get("Title") or "",
            "adet": adet,
            "liste_fiyati": round(brut / adet, 2) if adet else brut,
            "indirim": indirim,
            "tutar": max(brut - indirim, 0.0),
            "komisyon_orani": None,   # sipariş API'sinde yok; Finances API (hakediş) kapsamı
            "durum": durum,
        })
    toplam = amt(o.get("OrderTotal"))
    return {
        "siparis_no": o.get("AmazonOrderId"),
        "paket_id": o.get("AmazonOrderId"),
        "tarih": o.get("PurchaseDate"),
        "durum": durum,
        "brut_tutar": toplam or sum(s["tutar"] + s["indirim"] for s in satirlar),
        "toplam_indirim": sum(s["indirim"] for s in satirlar),
        "odenen_tutar": toplam or sum(s["tutar"] for s in satirlar),
        "kargo_firmasi": o.get("ShipServiceLevel"),
        "desi": None,
        "lojistik": o.get("FulfillmentChannel"),     # AFN = FBA, MFN = satıcı
        "para_birimi": para_birimi(o.get("OrderTotal")) or next(
            (para_birimi(k.get("ItemPrice")) for k in kalemler or [] if para_birimi(k.get("ItemPrice"))), None),
        "satirlar": satirlar,
    }


def urun_sade(u):
    ozet = next((s for s in (u.get("summaries") or []) if isinstance(s, dict)), {})
    durumlar = ozet.get("status") or []
    stok = sum(int(sayi(f.get("quantity"))) for f in (u.get("fulfillmentAvailability") or []) if isinstance(f, dict))
    fiyat = 0.0
    for t in (u.get("offers") or []):
        fiyat = amt(ilk(t, "price")) if isinstance(t, dict) else 0.0
        if fiyat:
            break
    sorunlar = [i for i in (u.get("issues") or []) if isinstance(i, dict)]
    hata = [i for i in sorunlar if str(i.get("severity", "")).upper() == "ERROR"]
    return {
        "sku": u.get("sku") or "",
        "barkod": ozet.get("asin") or "",
        "baslik": ozet.get("itemName") or "",
        "stok": stok,
        "liste_fiyati": fiyat,
        "satis_fiyati": fiyat,
        "onayli": not hata,
        "satista": "BUYABLE" in durumlar,
        "arsivli": False,
        "durum": ",".join(durumlar) or None,
        "sorun_sayisi": len(sorunlar),
        "hata_sayisi": len(hata),
        "ilk_hata": (str(hata[0].get("message", ""))[:200] if hata else None),
    }


def iptal_mi(d):
    return isinstance(d, str) and d in ("Canceled", "Cancelled", "Unfulfillable")


def iade_mi(d):
    return False  # sipariş durumu iade taşımaz (iade/geri ödeme: Finances/Returns kapsamı)


def ozet_uret(siparisler, urunler, katalog=None, simdi=None):
    o = temel.ozet_uret(siparisler, urunler, [], katalog, iptal_mi, iade_mi, simdi)
    o["bekleyen_soru"] = None
    yabanci = sorted({p["para_birimi"] for p in siparisler if p.get("para_birimi") and p["para_birimi"] != PARA_BIRIMI})
    if yabanci:
        o["not"] += (f" UYARI: {', '.join(yabanci)} para biriminde sipariş var; gecerli_ciro_tl bu tutarları TL gibi "
                     "topladı, ciroya güvenme (kur çevrimi yapılmadı).")
    o["kalemsiz_siparis"] = sum(1 for p in siparisler if not p["satirlar"])
    if o["kalemsiz_siparis"]:
        o["not"] += (f" UYARI: {o['kalemsiz_siparis']} siparişin kalemi çekilemedi (limit/hata); SKU bazlı sayılar eksik.")
    o["iade_notu"] = "İade/geri ödeme bu bağlayıcıda yok; iade_paket her zaman 0'dır, iade oranı hakkında yorum yapma."
    return o


# ---------- çekim ----------

def _iso_utc(t):
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def siparisleri_cek(ist, gun, kalemleri_cek=True, simdi=None):
    simdi = simdi or datetime.now(timezone.utc)
    gun = max(1, min(int(gun), temel.MAKS_GUN))
    sorgu = {"MarketplaceIds": ist.pazar, "CreatedAfter": _iso_utc(simdi - timedelta(days=gun)),
             "CreatedBefore": _iso_utc(simdi - timedelta(minutes=3)), "MaxResultsPerPage": SIPARIS_SAYFA}
    ham, token = [], None
    for _ in range(MAKS_SAYFA):
        yanit = ist.al(URL_SIPARIS, {**sorgu, **({"NextToken": token} if token else {})}, "siparis")
        yuk = yanit.get("payload") if isinstance(yanit, dict) else None
        if not isinstance(yuk, dict):
            raise BaglayiciHatasi("siparis: yanıtta payload yok")
        ham.extend(o for o in (yuk.get("Orders") or []) if isinstance(o, dict))
        token = yuk.get("NextToken")
        if not token:
            break
    sonuc, goruldu = [], set()
    for sayac, o in enumerate(ham):
        kimlik = o.get("AmazonOrderId")
        if not kimlik or kimlik in goruldu:
            continue
        goruldu.add(kimlik)
        kalemler = []
        if kalemleri_cek and sayac < MAKS_KALEMLI_SIPARIS and o.get("OrderStatus") != "Pending":
            try:
                kalemler = kalemleri_oku(ist, kimlik)
            except BaglayiciHatasi:
                kalemler = []   # tek siparişin kalemi düşerse hepsini düşürme; özet kalemsiz_siparis'i sayar
            ist.bekle(KALEM_ARASI_SN)
        sonuc.append(siparis_sade(o, kalemler))
    return sonuc


def kalemleri_oku(ist, siparis_id):
    kalemler, token = [], None
    for _ in range(MAKS_SAYFA):
        yanit = ist.al(URL_KALEMLER.format(id=urllib.parse.quote(siparis_id, safe="")),
                       {"NextToken": token} if token else {}, "kalem")
        yuk = yanit.get("payload") if isinstance(yanit, dict) else {}
        kalemler.extend(k for k in ((yuk or {}).get("OrderItems") or []) if isinstance(k, dict))
        token = (yuk or {}).get("NextToken")
        if not token:
            break
    return kalemler


def urunleri_cek(ist):
    sorgu = {"marketplaceIds": ist.pazar, "pageSize": LISTELEME_SAYFA,
             "includedData": "summaries,offers,fulfillmentAvailability,issues"}
    sonuc, token = [], None
    for _ in range(MAKS_SAYFA):
        yanit = ist.al(URL_LISTELEME.format(satici=urllib.parse.quote(ist.satici, safe="")),
                       {**sorgu, **({"pageToken": token} if token else {})}, "listeleme")
        if not isinstance(yanit, dict):
            raise BaglayiciHatasi("listeleme: beklenmeyen yanıt")
        sonuc.extend(urun_sade(u) for u in (yanit.get("items") or []) if isinstance(u, dict))
        sayfa = yanit.get("pagination")
        token = sayfa.get("nextToken") if isinstance(sayfa, dict) else None
        if not token:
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
    simdi = datetime.now(timezone.utc)
    sip = {"MarketplaceIds": ist.pazar, "CreatedAfter": _iso_utc(simdi - timedelta(days=7)),
           "CreatedBefore": _iso_utc(simdi - timedelta(minutes=3)), "MaxResultsPerPage": 1}
    liste_sip = lambda v: ((v.get("payload") or {}).get("Orders") or []) if isinstance(v, dict) else []  # noqa: E731
    liste_urun = lambda v: (v.get("items") or []) if isinstance(v, dict) else []  # noqa: E731
    temel.sema_yaz({
        "siparis": (lambda: ist.al(URL_SIPARIS, sip, "siparis"), liste_sip),
        "listeleme": (lambda: ist.al(URL_LISTELEME.format(satici=urllib.parse.quote(ist.satici, safe="")),
                                     {"marketplaceIds": ist.pazar, "pageSize": 1,
                                      "includedData": "summaries,offers,fulfillmentAvailability,issues"}, "listeleme"),
                      liste_urun),
    })


def main():
    ap = argparse.ArgumentParser(description="Amazon.com.tr salt-okuma çekimi")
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
        raise SystemExit(f"Amazon: {e}")
    for y in yazilan:
        print("yazıldı:", os.path.relpath(y, ortak.KOK))
    for k, h in hatalar.items():
        print(f"UYARI {k}: {h}", file=sys.stderr)


if __name__ == "__main__":
    main()
