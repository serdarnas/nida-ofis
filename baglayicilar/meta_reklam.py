#!/usr/bin/env python3
"""Meta Reklamlar (Facebook/Instagram Ads) salt-okuma bağlayıcısı (yalnız stdlib).

python baglayicilar/meta_reklam.py              # son 30 gün: kampanya harcaması, tıklama, satın alma, ROAS
python baglayicilar/meta_reklam.py --gun 14
python baglayicilar/meta_reklam.py --sema       # her uçtan 1 kayıt: yalnız ALAN ADLARI ve tipler (değer yok)

Doğrulama durumu (DİKKAT): Marketing API Insights uçları ve alan adları (/act_{id}/insights, spend, actions, action_values,
account_currency) Meta'nın bilinen sözleşmesinden yazıldı; gerçek hesapla denenmedi. `--sema` ilk testtir.
İzin: yalnız `ads_read`. Kampanya oluşturma/bütçe/duraklatma izinleri (`ads_management`) İSTENMEZ ve kullanılmaz.

Kimlik: `.env`: META_REKLAM_HESAP_ID (yalnız rakamlar; `act_` öneki kodda eklenir), META_REKLAM_ANAHTARI.
Anahtar `Authorization: Bearer` başlığıyla gider. Sayfa anahtarından AYRIDIR.

ROAS dürüstlüğü: satın alma ve gelir Meta'nın kendi takibinden (piksel/CAPI) gelir. Satışlarınız pazaryerinde oluyorsa Meta
"satın alma" görmez; bu durumda ROAS HESAPLANMAZ (None) ve not düşülür. Para birimi hesabınkidir (TRY değilse uyarı).
Sayılar nedensellik göstermez, belirtidir.

Çıktı (`veri/meta_reklam/`, git'e girmez): kampanyalar.json, ozet.json.
"""
import argparse
import json
import os
import sys
import time
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from baglayicilar import meta, temel  # noqa: E402
from baglayicilar.temel import BaglayiciHatasi  # noqa: E402
import ortak  # noqa: E402

VARSAYILAN_GUN = 30
SAYFA_BOYUT = 100
MAKS_SAYFA = 10
PAY_ESIGI = 0.10                # toplam harcamanın bu payından fazlasını harcayan kampanya "önemli"
DUSUK_ROAS = 1.0
CIKTI_DIZINI = os.path.join(ortak.VERI_DIZINI, "meta_reklam")
ALANLAR = "campaign_id,campaign_name,spend,impressions,clicks,actions,action_values,account_currency"
SATIN_ALMA = ("omni_purchase", "purchase", "offsite_conversion.fb_pixel_purchase")
DESTEKLENMEYEN = {"yazma": "Kampanya/bütçe/duraklatma yok: bağlayıcı yalnız okur.",
                  "pazaryeri_reklami": "Trendyol/Hepsiburada/Amazon sponsorlu reklamları ayrı kaynaklardır, dahil değil."}


def sayi(x):
    """Marketing API sayıları metin olarak döner ("12.50"); çözülemezse 0."""
    try:
        return 0.0 if isinstance(x, bool) else float(x)
    except (TypeError, ValueError):
        return 0.0


def kimlik_oku():
    hesap = os.environ.get("META_REKLAM_HESAP_ID", "").strip()
    anahtar = os.environ.get("META_REKLAM_ANAHTARI", "").strip()
    eksik = [a for a, d in (("META_REKLAM_HESAP_ID", hesap), ("META_REKLAM_ANAHTARI", anahtar)) if not d]
    if eksik:
        raise BaglayiciHatasi("eksik ortam değişkeni (.env): " + ", ".join(eksik))
    if not hesap.isdigit():
        raise BaglayiciHatasi("META_REKLAM_HESAP_ID yalnız rakam olmalı (act_ öneki yazmayın)")
    return hesap, anahtar


class Istemci(meta.Istemci):
    def __init__(self, hesap_id, anahtar, http_al=None, uyku=time.sleep):
        super().__init__(f"act_{hesap_id}", anahtar, "", http_al, uyku)


def _eylem_degeri(liste, turler=SATIN_ALMA):
    """actions/action_values listesinden ilk bulunan satın alma türünün değeri; hiçbiri yoksa None."""
    if not isinstance(liste, list):
        return None
    harita = {i.get("action_type"): sayi(i.get("value")) for i in liste if isinstance(i, dict)}
    for t in turler:
        if t in harita:
            return harita[t]
    return None


def kampanya_sade(k):
    harcama, tiklama, gosterim = sayi(k.get("spend")), int(sayi(k.get("clicks"))), int(sayi(k.get("impressions")))
    adet, gelir = _eylem_degeri(k.get("actions")), _eylem_degeri(k.get("action_values"))
    return {"id": k.get("campaign_id"), "ad": str(k.get("campaign_name") or "")[:120], "harcama": round(harcama, 2), "gosterim": gosterim,
            "tiklama": tiklama, "satin_alma": int(adet) if adet is not None else None, "gelir": round(gelir, 2) if gelir is not None else None,
            "para_birimi": k.get("account_currency")}


def _oranlar(g, h=None):
    harcama, tik, gos = g["harcama"], g["tiklama"], g["gosterim"]
    g["ctr"] = round(tik / gos, 4) if gos else None
    g["tiklama_basi_maliyet"] = round(harcama / tik, 2) if tik else None
    g["roas"] = round(g["gelir"] / harcama, 2) if harcama > 0 and g.get("gelir") else None      # gelir yoksa/0 ise tahmin edilmez
    return g


def cek(ist, gun, simdi=None):
    simdi = simdi or datetime.now(temel.TR)
    aralik = json.dumps({"since": (simdi - timedelta(days=gun)).strftime("%Y-%m-%d"), "until": simdi.strftime("%Y-%m-%d")})
    sonuc, imlec = [], None
    for _ in range(MAKS_SAYFA):
        sorgu = {"level": "campaign", "fields": ALANLAR, "time_range": aralik, "limit": SAYFA_BOYUT}
        if imlec:
            sorgu["after"] = imlec
        y = ist.graf(f"{ist.sayfa_id}/insights", sorgu, "reklam_insights")
        parca = [i for i in (y.get("data") or []) if isinstance(i, dict)]
        sonuc.extend(kampanya_sade(i) for i in parca)
        imlec = ((y.get("paging") or {}).get("cursors") or {}).get("after")
        if not parca or not imlec or not (y.get("paging") or {}).get("next"):
            break
    return sonuc


def ozet_uret(kampanyalar, gun=VARSAYILAN_GUN, simdi=None):
    simdi = simdi or datetime.now(temel.TR)
    paralar = sorted({k["para_birimi"] for k in kampanyalar if k.get("para_birimi")})
    kampanyalar = sorted((_oranlar(dict(k)) for k in kampanyalar), key=lambda x: x["harcama"], reverse=True)
    harcama = round(sum(k["harcama"] for k in kampanyalar), 2)
    adetler = [k["satin_alma"] for k in kampanyalar if k["satin_alma"] is not None]
    gelirler = [k["gelir"] for k in kampanyalar if k["gelir"] is not None]
    toplam = _oranlar({"harcama": harcama, "gosterim": sum(k["gosterim"] for k in kampanyalar), "tiklama": sum(k["tiklama"] for k in kampanyalar),
                       "satin_alma": sum(adetler) if adetler else None, "gelir": round(sum(gelirler), 2) if gelirler else None})
    notlar = ["Sayılar nedensellik göstermez, belirtidir. Satın alma/gelir Meta'nın kendi takibinden gelir."]
    izleme_yok = not adetler or not gelirler or sum(gelirler) == 0
    if izleme_yok and harcama > 0:
        notlar.append("Satın alma/gelir verisi yok: takip (piksel/CAPI) kurulu değil ya da satışlar pazaryerinde oluyor. ROAS HESAPLANMADI.")
    yabanci = [p for p in paralar if p != "TRY"]
    if yabanci:
        notlar.append(f"UYARI: hesap para birimi {', '.join(yabanci)}; tutarlar TL değildir (kur çevrimi yapılmadı).")
    dusuk = [] if izleme_yok else [{"id": k["id"], "ad": k["ad"], "harcama": k["harcama"], "roas": k["roas"]} for k in kampanyalar
                                   if harcama and k["harcama"] / harcama >= PAY_ESIGI and (k["roas"] is None or k["roas"] < DUSUK_ROAS)]
    return {"olusturma": simdi.isoformat(timespec="seconds"), "pencere_gun": gun, "para_birimleri": paralar, "kampanya_sayisi": len(kampanyalar),
            "toplam": toplam, "en_cok_harcayan": kampanyalar[:10], "dusuk_roas_kampanyalar": dusuk, "izleme_yok": bool(izleme_yok and harcama > 0),
            "not": " ".join(notlar), "desteklenmeyen": DESTEKLENMEYEN}


def calistir(ist, gun=VARSAYILAN_GUN, dizin=None):
    dizin = dizin or CIKTI_DIZINI
    kampanyalar = cek(ist, gun)
    yazilan = [temel.yaz("kampanyalar.json", kampanyalar, dizin), temel.yaz("ozet.json", ozet_uret(kampanyalar, gun), dizin)]
    return yazilan, {}


def sema_goster(ist):
    aralik = json.dumps({"since": (datetime.now(temel.TR) - timedelta(days=7)).strftime("%Y-%m-%d"), "until": datetime.now(temel.TR).strftime("%Y-%m-%d")})
    temel.sema_yaz({
        "hesap": (lambda: ist.graf(ist.sayfa_id, {"fields": "name,account_status,currency"}, "reklam_hesap"), lambda v: [v]),
        "insights": (lambda: ist.graf(f"{ist.sayfa_id}/insights", {"level": "campaign", "fields": ALANLAR, "time_range": aralik, "limit": 1}, "reklam_insights"),
                     lambda v: v.get("data") or []),
    })


def main():
    ap = argparse.ArgumentParser(description="Meta Reklamlar salt-okuma çekimi")
    ap.add_argument("--gun", type=int, default=VARSAYILAN_GUN)
    ap.add_argument("--sema", action="store_true", help="yalnız alan adları/tipler (değer yok)")
    a = ap.parse_args()
    try:
        ist = Istemci(*kimlik_oku())
        if a.sema:
            return sema_goster(ist)
        yazilan, _ = calistir(ist, a.gun)
    except BaglayiciHatasi as e:
        raise SystemExit(f"Meta Reklam: {e}")
    for y in yazilan:
        print("yazıldı:", os.path.relpath(y, ortak.KOK))


if __name__ == "__main__":
    main()
