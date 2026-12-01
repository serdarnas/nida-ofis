#!/usr/bin/env python3
"""Ozon Seller API salt-okuma bağlayıcısı (yalnız stdlib).

python baglayicilar/ozon.py                  # son 30 gün FBS gönderileri + ürünler (bilgi + stok)
python baglayicilar/ozon.py --gun 60
python baglayicilar/ozon.py --sadece urun    # siparis | urun | hepsi(varsayılan)
python baglayicilar/ozon.py --sema           # her uçtan 1 kayıt: yalnız ALAN ADLARI ve tipler (değer yok)

Doğrulama durumu (DİKKAT):
- Taban adres `api-seller.ozon.ru`, `Client-Id` + `Api-Key` başlıkları ve uç yolları (/v3/posting/fbs/list,
  /v3/product/list, /v3/product/info/list, /v4/product/info/stocks) üçüncü taraf kaynaklarla doğrulandı; Ozon'un
  resmi belgesi otomatik okunamadı. Bir kaynak, /v3/posting/fbs/list'in kullanımdan kalkabileceğini ve yerine
  /v4 geleceğini belirtiyor: 404/410 gelirse `URL_GONDERI`'yi güncelle.
- Ozon Global (sınır ötesi, Türkiye satıcıları) hesaplarının aynı Seller API'yi ve aynı anahtarları kullandığı
  doğrulanamadı. Hesabın farklı bir API'ye bağlıysa bu bağlayıcı çalışmaz: `--sema` ilk testtir.
- Kapsam: FBS gönderileri. FBO/rFBS ve sınır ötesi lojistik şemaları ayrı uçlardır, dahil değil.

Kimlik: `.env`: OZON_CLIENT_ID, OZON_API_KEY (Satıcı kabini > Ayarlar > API anahtarları). Yalnız OKUMA rolü
(salt okunur anahtar) oluştur; kaynak bir anahtar süresi dolabilir, 401/403'te anahtarı yenile.

Güvenlik: mağazayı değiştiren hiçbir uç yok. Ozon okuma uçlarını da POST ile sunar; bu yüzden POST YALNIZ dört
sabit okuma sorgusu yoluna izinli (kodda beyaz liste). Müşteri/adres/analitik bölge alanları çıktıya KONMAZ.
Soru-cevap kapsam dışı: `bekleyen_soru: null`.

Çıktı (`veri/ozon/`, git'e girmez): siparisler.json, urunler.json, ozet.json (şema diğer kanallarla aynı).
"""
import argparse
import os
import sys
import time
from datetime import datetime, timedelta, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from baglayicilar import temel  # noqa: E402
from baglayicilar.temel import BaglayiciHatasi, ilk, sayi  # noqa: E402
import ortak  # noqa: E402

HOST = "api-seller.ozon.ru"
URL_GONDERI = f"https://{HOST}/v3/posting/fbs/list"
URL_URUN_LISTE = f"https://{HOST}/v3/product/list"
URL_URUN_BILGI = f"https://{HOST}/v3/product/info/list"
URL_STOK = f"https://{HOST}/v4/product/info/stocks"
IZINLI_POST = {(HOST, "/v3/posting/fbs/list"), (HOST, "/v3/product/list"),
               (HOST, "/v3/product/info/list"), (HOST, "/v4/product/info/stocks")}

GONDERI_SAYFA = 100
URUN_SAYFA = 1000
BILGI_PARCA = 1000
STOK_SAYFA = 100
MAKS_SAYFA = 200
DILIM_GUN = 30
VARSAYILAN_GUN = 30
PARA_BIRIMI = "TRY"
CIKTI_DIZINI = os.path.join(ortak.KOK, "veri", "ozon")
DESTEKLENMEYEN = {"soru": "Ozon soru-cevap ucu kapsam dışı; satıcı kabininden kontrol et.",
                  "kapsam": "Yalnız FBS gönderileri; FBO/rFBS ve sınır ötesi lojistik gönderileri dahil değil."}


def kimlik_oku():
    cid = os.environ.get("OZON_CLIENT_ID", "").strip()
    anahtar = os.environ.get("OZON_API_KEY", "").strip()
    eksik = [ad for ad, d in (("OZON_CLIENT_ID", cid), ("OZON_API_KEY", anahtar)) if not d]
    if eksik:
        raise BaglayiciHatasi("eksik ortam değişkeni (.env): " + ", ".join(eksik))
    return cid, anahtar


class Istemci(temel.HttpIstemci):
    def __init__(self, client_id, api_key, http_al=None, uyku=time.sleep):
        super().__init__({HOST}, {"Client-Id": client_id, "Api-Key": api_key, "Accept": "application/json"},
                         http_al, uyku, izinli_post=IZINLI_POST)

    def sorgu(self, url, govde, etiket):
        import json
        yanit = self.post_url(url, json.dumps(govde).encode("utf-8"), "application/json", etiket)
        if not isinstance(yanit, dict):
            raise BaglayiciHatasi(f"{etiket}: beklenmeyen yanıt")
        return yanit


def _sonuc(yanit):
    """Ozon yanıtı ya {"result": {...}} ya da doğrudan {...}."""
    r = yanit.get("result")
    return r if isinstance(r, dict) else yanit


def _liste(yanit, *anahtarlar):
    kok = _sonuc(yanit)
    for k in anahtarlar:
        v = kok.get(k)
        if isinstance(v, list):
            return v
    return []


def _fiyat(x):
    try:
        return float(str(x).replace(",", "."))
    except (TypeError, ValueError):
        return 0.0


# ---------- sadeleştirme (yalnız beyaz liste; PII atılır) ----------

def gonderi_sade(g):
    durum = g.get("status")
    mali = {}
    fd = g.get("financial_data")
    for m in ((fd or {}).get("products") or []) if isinstance(fd, dict) else []:
        if isinstance(m, dict):
            mali[str(ilk(m, "product_id", "sku"))] = m
    satirlar, para = [], None
    for u in (g.get("products") or []):
        if not isinstance(u, dict):
            continue
        adet = int(sayi(u.get("quantity")))
        fiyat = _fiyat(u.get("price"))
        m = mali.get(str(u.get("sku")), {})
        para = para or u.get("currency_code")
        indirim = _fiyat(m.get("total_discount_value"))
        satirlar.append({
            "sku": u.get("offer_id") or "",
            "barkod": str(u.get("sku") or ""),
            "urun": u.get("name") or "",
            "adet": adet,
            "liste_fiyati": fiyat,
            "indirim": indirim,
            "tutar": fiyat * adet,
            "komisyon_orani": m.get("commission_percent"),
            "durum": durum,
        })
    toplam = sum(s["tutar"] for s in satirlar)
    teslimat = g.get("delivery_method")
    return {
        "siparis_no": ilk(g, "order_number", "posting_number"),
        "paket_id": g.get("posting_number"),
        "tarih": ilk(g, "in_process_at", "created_at"),
        "durum": durum,
        "brut_tutar": toplam,
        "toplam_indirim": sum(s["indirim"] for s in satirlar),
        "odenen_tutar": toplam,
        "kargo_firmasi": (teslimat or {}).get("name") if isinstance(teslimat, dict) else None,
        "desi": None,
        "para_birimi": para,
        "satirlar": satirlar,
    }


def urun_sade(b, stok=None):
    """b: /v3/product/info/list kaydı; stok: {'mevcut': n, 'rezerve': n} ya da None (bilinmiyor)."""
    durumlar = b.get("statuses") if isinstance(b.get("statuses"), dict) else {}
    durum = ilk(durumlar, "status", "state", varsayilan=None)
    gorunur = ilk(b, "visible", varsayilan=None)
    arsiv = bool(b.get("is_archived") or b.get("is_autoarchived"))
    barkodlar = b.get("barcodes") if isinstance(b.get("barcodes"), list) else []
    barkod = ilk(b, "barcode", varsayilan=(barkodlar[0] if barkodlar else ""))
    hata = [str(i.get("description") or i.get("code") or "")[:200]
            for i in (b.get("errors") or []) if isinstance(i, dict)]
    return {
        "sku": b.get("offer_id") or "",
        "barkod": str(barkod or ""),
        "baslik": b.get("name") or "",
        "stok": max(stok["mevcut"] - stok["rezerve"], 0) if stok else 0,
        "stok_bilinmiyor": stok is None,
        "rezerve": stok["rezerve"] if stok else None,
        "liste_fiyati": _fiyat(ilk(b, "old_price", "price")),
        "satis_fiyati": _fiyat(b.get("price")),
        "para_birimi": b.get("currency_code"),
        "onayli": durum not in ("failed_moderation", "failed_validation", "declined", "invalid") and not hata,
        "satista": (gorunur is not False) and durum in (None, "price_sent", "processed", "imported", "") and not arsiv,
        "arsivli": arsiv,
        "durum": durum,
        "ilk_hata": hata[0] if hata else None,
    }


def iptal_mi(d):
    return isinstance(d, str) and "cancel" in d.lower()


def iade_mi(d):
    return isinstance(d, str) and any(k in d.lower() for k in ("return", "not_accepted"))


def ozet_uret(siparisler, urunler, katalog=None, simdi=None):
    o = temel.ozet_uret(siparisler, urunler, [], katalog, iptal_mi, iade_mi, simdi)
    o["bekleyen_soru"] = None
    paralar = sorted({p["para_birimi"] for p in siparisler if p.get("para_birimi")}
                     | {u["para_birimi"] for u in urunler if u.get("para_birimi")})
    yabanci = [p for p in paralar if p != PARA_BIRIMI]
    if yabanci:
        o["not"] += (f" UYARI: {', '.join(yabanci)} para biriminde veri var; gecerli_ciro_tl ve fiyatlar TL değildir "
                     "(kur çevrimi yapılmadı): TL marjı hesaplama, ciroyu TL diye raporlama.")
    bilinmeyen = [u["sku"] for u in urunler if u.get("stok_bilinmiyor")]
    if bilinmeyen:
        o["not"] += f" UYARI: {len(bilinmeyen)} ürünün stoğu çekilemedi; dusuk_stok eksik olabilir."
    o["para_birimleri"] = paralar
    return o


# ---------- çekim ----------

def _iso(t):
    return t.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.000Z")


def gonderileri_cek(ist, gun, simdi=None):
    simdi = simdi or datetime.now(timezone.utc)
    sonuc, goruldu = [], set()
    for bas, bit in temel.zaman_dilimleri(gun, simdi, dilim_gun=DILIM_GUN):
        offset = 0
        for _ in range(MAKS_SAYFA):
            yanit = ist.sorgu(URL_GONDERI, {"dir": "DESC", "filter": {"since": _iso(bas), "to": _iso(bit)},
                                            "limit": GONDERI_SAYFA, "offset": offset,
                                            "with": {"financial_data": True}}, "siparis")
            parca = [g for g in _liste(yanit, "postings") if isinstance(g, dict)]
            for g in parca:
                kimlik = g.get("posting_number")
                if kimlik and kimlik in goruldu:
                    continue
                goruldu.add(kimlik)
                sonuc.append(gonderi_sade(g))
            sonraki = _sonuc(yanit).get("has_next")
            if not parca or sonraki is False or (sonraki is None and len(parca) < GONDERI_SAYFA):
                break
            offset += GONDERI_SAYFA
    return sonuc


def urun_kimlikleri(ist):
    kimlikler, son = [], ""
    for _ in range(MAKS_SAYFA):
        yanit = ist.sorgu(URL_URUN_LISTE, {"filter": {"visibility": "ALL"}, "last_id": son, "limit": URUN_SAYFA},
                          "urun_liste")
        parca = [i for i in _liste(yanit, "items") if isinstance(i, dict)]
        kimlikler.extend(i["product_id"] for i in parca if i.get("product_id") is not None)
        son = _sonuc(yanit).get("last_id") or ""
        if not parca or not son:
            break
    return kimlikler


def stoklari_cek(ist):
    """offer_id -> {'mevcut', 'rezerve'} (tüm depo/şema türleri toplanır)."""
    harita, imlec = {}, ""
    for _ in range(MAKS_SAYFA):
        yanit = ist.sorgu(URL_STOK, {"filter": {"visibility": "ALL"}, "limit": STOK_SAYFA, "cursor": imlec}, "stok")
        parca = [i for i in _liste(yanit, "items") if isinstance(i, dict)]
        for i in parca:
            k = harita.setdefault(i.get("offer_id") or str(i.get("product_id")), {"mevcut": 0, "rezerve": 0})
            for s in (i.get("stocks") or []):
                if isinstance(s, dict):
                    k["mevcut"] += int(sayi(s.get("present")))
                    k["rezerve"] += int(sayi(s.get("reserved")))
        imlec = _sonuc(yanit).get("cursor") or ""
        if not parca or not imlec:
            break
    return harita


def urunleri_cek(ist):
    kimlikler = urun_kimlikleri(ist)
    bilgiler = []
    for i in range(0, len(kimlikler), BILGI_PARCA):
        yanit = ist.sorgu(URL_URUN_BILGI, {"product_id": kimlikler[i:i + BILGI_PARCA]}, "urun_bilgi")
        bilgiler.extend(b for b in _liste(yanit, "items") if isinstance(b, dict))
    stoklar = stoklari_cek(ist) if bilgiler else {}
    return [urun_sade(b, stoklar.get(b.get("offer_id") or str(b.get("id")))) for b in bilgiler]


def calistir(ist, gun=VARSAYILAN_GUN, sadece="hepsi", dizin=None, katalog=None):
    kaynaklar = {"siparis": ("siparisler.json", lambda: gonderileri_cek(ist, gun)),
                 "urun": ("urunler.json", lambda: urunleri_cek(ist))}
    return temel.calistir_kaynaklar(
        kaynaklar, sadece, dizin or CIKTI_DIZINI, katalog,
        lambda v, k: ozet_uret(v.get("siparis", []), v.get("urun", []), k),
        desteklenmeyen=DESTEKLENMEYEN)


def sema_goster(ist):
    simdi = datetime.now(timezone.utc)
    gonderi = {"dir": "DESC", "filter": {"since": _iso(simdi - timedelta(days=7)), "to": _iso(simdi)},
               "limit": 1, "offset": 0, "with": {"financial_data": True}}
    temel.sema_yaz({
        "gonderi": (lambda: ist.sorgu(URL_GONDERI, gonderi, "siparis"), lambda v: _liste(v, "postings")),
        "urun_liste": (lambda: ist.sorgu(URL_URUN_LISTE, {"filter": {"visibility": "ALL"}, "last_id": "", "limit": 1},
                                         "urun_liste"), lambda v: _liste(v, "items")),
        "stok": (lambda: ist.sorgu(URL_STOK, {"filter": {"visibility": "ALL"}, "limit": 1, "cursor": ""}, "stok"),
                 lambda v: _liste(v, "items")),
    })


def main():
    ap = argparse.ArgumentParser(description="Ozon salt-okuma çekimi")
    ap.add_argument("--gun", type=int, default=VARSAYILAN_GUN, help=f"kaç gün geriye (en çok {temel.MAKS_GUN})")
    ap.add_argument("--sadece", choices=("hepsi", "siparis", "urun"), default="hepsi")
    ap.add_argument("--sema", action="store_true", help="yalnız alan adları/tipler (değer yok)")
    a = ap.parse_args()
    try:
        ist = Istemci(*kimlik_oku())
        if a.sema:
            return sema_goster(ist)
        yazilan, hatalar = calistir(ist, a.gun, a.sadece)
    except BaglayiciHatasi as e:
        raise SystemExit(f"Ozon: {e}")
    for y in yazilan:
        print("yazıldı:", os.path.relpath(y, ortak.KOK))
    for k, h in hatalar.items():
        print(f"UYARI {k}: {h}", file=sys.stderr)


if __name__ == "__main__":
    main()
