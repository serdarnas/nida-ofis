#!/usr/bin/env python3
"""Satış analizleri (Faz 3): marj, stok senkronu, listeleme/kapsam. Yalnız stdlib, ağ yok, MODEL YOK.

Kanal bağlayıcılarının çıktılarını (`veri/<kanal>/urunler.json`, `siparisler.json`) ana katalogla (`veri/urunler.csv`)
birleştirir ve hesapları KODLA yapar; ajanlar yalnız yorumlar. Hiçbir değer tahmin edilmez: komisyon/kargo/maliyet
bilinmiyorsa marj hesaplanmaz, "eksik veri" olarak listelenir.

python baglayicilar/analiz.py            # veri/analiz/{marj,stok_senkron,listeleme,ozet}.json
python baglayicilar/analiz.py --sema     # hangi kanalda kaç ürün var, hangi SKU eşleşmesi tutuyor (değer yok)

Varsayımlar `veri/analiz.json` içindedir (şablon: veri/analiz.example.json). Marj formülü (tutarlar TL):
  net_satis  = fiyat / (1 + kdv)                       fiyat KDV DAHİL, maliyetler KDV HARİÇ
  komisyon   = fiyat * komisyon_orani                  komisyon KDV-dahil fiyat üzerinden kesilir; komisyonun KDV'si mahsup
                                                       edilir varsayılır (muhasebeyle doğrula)
  net_marj   = net_satis*(1 - reklam_payi) - maliyet - ambalaj - komisyon - kargo - siparis_basi_tl
  marj_orani = net_marj / net_satis
  hedef fiyat: net_marj/net_satis = hedef_marj olan en düşük KDV-dahil fiyat.
"""
import argparse
import json
import os
import re
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from baglayicilar import ithal, temel  # noqa: E402
from baglayicilar.temel import BaglayiciHatasi  # noqa: E402
import ortak  # noqa: E402

KANALLAR = ("trendyol", "hepsiburada", "n11", "pazarama", "pttavm", "akilliesnaf", "amazon", "ozon", "temu", "nidazeytin")
KANAL_KOD_SUTUNU = {"trendyol": "trendyol_kodu", "hepsiburada": "hepsiburada_kodu", "n11": "n11_kodu",
                    "pazarama": "pazarama_kodu", "pttavm": "pttavm_kodu", "amazon": "amazon_asin",
                    "ozon": "ozon_kodu", "temu": "temu_kodu"}
VERI_KOK = os.path.join(ortak.KOK, "veri")
AYAR_DOSYASI = os.path.join(VERI_KOK, "analiz.json")
AYAR_ORNEGI = os.path.join(VERI_KOK, "analiz.example.json")
CIKTI_DIZINI = os.path.join(VERI_KOK, "analiz")
GORUNUR = 25

VARSAYILAN = {"hedef_marj": 0.15, "min_marj": 0.05, "komisyon_orani": {}, "kargo_tarifesi": {}, "reklam_payi": {},
              "siparis_basi_tl": {}, "hedef_kanallar": [], "para_birimi": "TRY", "fiyat_fark_esigi": 0.15,
              "baslik": {"marka_anahtarlari": ["nida"], "bolge_anahtarlari": ["edremit"],
                         "min_uzunluk": 30, "max_uzunluk": 120}}


def ayar_yukle(yol=None, ornek=None):
    for aday in (yol or AYAR_DOSYASI, ornek or AYAR_ORNEGI):
        if os.path.isfile(aday):
            try:
                with open(aday, encoding="utf-8") as f:
                    veri = json.load(f)
            except (OSError, ValueError):
                break
            if isinstance(veri, dict):
                s = json.loads(json.dumps(VARSAYILAN))
                for k, v in veri.items():
                    if k.startswith("_"):
                        continue
                    s[k] = {**s[k], **v} if isinstance(v, dict) and isinstance(s.get(k), dict) else v
                return s
    return json.loads(json.dumps(VARSAYILAN))


def oran(x):
    """18 ya da '18' ya da 0.18 -> 0.18. Boş/çözülemeyen -> None."""
    if x in (None, ""):
        return None
    v = ithal.tr_sayi(x)
    if v <= 0:
        return None
    return v / 100 if v >= 1 else v   # 1 ve üstü yüzde sayılır (%100 komisyon olamaz)


def sayi(x):
    return None if str(x if x is not None else "").strip() == "" else ithal.tr_sayi(x)


# ---------- girdiler ----------

def katalog_oku(yol=None):
    yol = yol or temel.katalog_yolu()
    if not os.path.isfile(yol):
        raise BaglayiciHatasi("veri/urunler.csv yok: ürün/maliyet kataloğu gerekli")
    return temel.katalog_oku(yol)


def _json(yol):
    try:
        with open(yol, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def kanal_verisi(veri_kok=None):
    kok = veri_kok or VERI_KOK
    sonuc = {}
    for k in KANALLAR:
        urunler = _json(os.path.join(kok, k, "urunler.json"))
        if isinstance(urunler, list):
            sonuc[k] = {"urunler": urunler, "siparisler": _json(os.path.join(kok, k, "siparisler.json")) or []}
    return sonuc


def _anahtar(x):
    return re.sub(r"\s+", "", str(x or "")).lower()


def eslestirme_indeksi(katalog, kanal):
    idx = {}
    kod = KANAL_KOD_SUTUNU.get(kanal)
    for sku, m in katalog.items():
        for deger in (sku, m.get(kod) if kod else None, m.get("barkod")):
            if _anahtar(deger):
                idx.setdefault(_anahtar(deger), sku)
    return idx


def eslestir(urun, idx):
    for alan in ("sku", "barkod"):
        s = idx.get(_anahtar(urun.get(alan)))
        if s:
            return s
    return None


def siparis_komisyonlari(siparisler):
    """sku -> ortalama komisyon oranı (siparis satırlarındaki komisyon_orani)."""
    toplam = {}
    for p in siparisler:
        for s in p.get("satirlar", []):
            o = oran(s.get("komisyon_orani"))
            if o and s.get("sku"):
                t = toplam.setdefault(_anahtar(s["sku"]), [0.0, 0])
                t[0] += o
                t[1] += 1
    return {k: v[0] / v[1] for k, v in toplam.items()}


# ---------- marj ----------

def kargo_tl(tarife, desi):
    """tarife: [[desi_max, tl], ...]. desi bilinmiyorsa ya da tarife yoksa None."""
    if not tarife or desi in (None, ""):
        return None
    for ust, tl in sorted(tarife, key=lambda x: x[0]):
        if desi <= ust:
            return float(tl)
    return None   # tarifenin üstünde desi: tahmin etme


def hedef_fiyat(maliyet_toplam, kdv, komisyon, reklam, hedef):
    """net_marj/net_satis = hedef olan KDV-dahil fiyat; imkânsızsa None."""
    payda = (1 - reklam - hedef) / (1 + kdv) - komisyon
    return None if payda <= 0 else round(maliyet_toplam / payda, 2)


def marj_hesapla(kanal, sku, urun, m, ayar, sip_kom):
    fiyat = urun.get("satis_fiyati") or 0.0
    satir = {"sku": sku, "kanal": kanal, "fiyat": fiyat, "durum": None, "eksik": []}
    para = urun.get("para_birimi")
    if para and para != ayar["para_birimi"]:
        satir["durum"], satir["not"] = "para_birimi_tl_degil", f"{para}: TL marjı hesaplanmadı"
        return satir
    kdv = sayi(m.get("kdv_orani"))
    maliyet, ambalaj = sayi(m.get("birim_maliyet_tl")), sayi(m.get("ambalaj_maliyet_tl"))
    kom_kaynak = None
    kom = oran(urun.get("komisyon_orani"))
    if kom:
        kom_kaynak = "kanal_urun_verisi"
    elif sip_kom.get(_anahtar(sku)):
        kom, kom_kaynak = sip_kom[_anahtar(sku)], "siparis_ortalamasi"
    elif oran(ayar["komisyon_orani"].get(kanal)):
        kom, kom_kaynak = oran(ayar["komisyon_orani"][kanal]), "ayar"
    for ad, deger in (("fiyat", fiyat or None), ("kdv_orani", kdv), ("birim_maliyet_tl", maliyet), ("komisyon_orani", kom)):
        if deger is None:
            satir["eksik"].append(ad)
    if satir["eksik"]:
        satir["durum"] = "hesaplanamadi"
        return satir
    kdv = kdv / 100 if kdv >= 1 else kdv   # 1 -> %1, 10 -> %10, 0.1 -> %10
    ambalaj = ambalaj or 0.0
    reklam = oran(ayar["reklam_payi"].get(kanal)) or 0.0
    sbt = float(ayar["siparis_basi_tl"].get(kanal) or 0.0)
    kargo = kargo_tl(ayar["kargo_tarifesi"].get(kanal), sayi(m.get("desi")))
    net_satis = fiyat / (1 + kdv)
    komisyon_tl = fiyat * kom
    ortak_maliyet = maliyet + ambalaj + komisyon_tl + sbt
    satir.update({"kdv": kdv, "maliyet": maliyet, "ambalaj": ambalaj, "komisyon_orani": round(kom, 4),
                  "komisyon_kaynagi": kom_kaynak, "komisyon_tl": round(komisyon_tl, 2), "reklam_orani": reklam,
                  "siparis_basi_tl": sbt, "kargo_tl": kargo, "net_satis": round(net_satis, 2)})
    marj_kargosuz = net_satis * (1 - reklam) - ortak_maliyet
    satir["marj_kargo_oncesi_tl"] = round(marj_kargosuz, 2)
    if kargo is None:
        satir["durum"] = "kargo_eksik"
        satir["eksik"].append("kargo_tarifesi" if not ayar["kargo_tarifesi"].get(kanal) else "desi")
        satir["not"] = "Kargo bilinmiyor: net marj hesaplanmadı; kargo_oncesi_tl üst sınırdır."
        return satir
    net = marj_kargosuz - kargo
    satir["net_marj_tl"] = round(net, 2)
    satir["net_marj_orani"] = round(net / net_satis, 4) if net_satis else None
    satir["hedef_fiyat"] = hedef_fiyat(maliyet + ambalaj + kargo + sbt, kdv, kom, reklam, ayar["hedef_marj"])
    satir["durum"] = "zarar" if net < 0 else ("dusuk" if satir["net_marj_orani"] < ayar["min_marj"] else "iyi")
    return satir


def marj_analizi(katalog, kanallar, ayar):
    satirlar = []
    for kanal, v in kanallar.items():
        idx, sip_kom = eslestirme_indeksi(katalog, kanal), siparis_komisyonlari(v["siparisler"])
        for u in v["urunler"]:
            if u.get("arsivli") or not u.get("satis_fiyati"):
                continue
            sku = eslestir(u, idx)
            if sku:
                satirlar.append(marj_hesapla(kanal, sku, u, katalog[sku], ayar, sip_kom))
    return satirlar


# ---------- stok senkronu ----------

def stok_senkron(katalog, kanallar):
    bulgular, eksik_master = [], []
    kanal_stok = {}
    for kanal, v in kanallar.items():
        idx = eslestirme_indeksi(katalog, kanal)
        for u in v["urunler"]:
            if u.get("stok_bilinmiyor"):
                continue
            sku = eslestir(u, idx)
            if sku and not u.get("arsivli"):
                kanal_stok.setdefault(sku, {})[kanal] = {"stok": u.get("stok", 0), "satista": bool(u.get("satista", True))}
    for sku, kanal_listesi in kanal_stok.items():
        m = katalog[sku]
        ana, min_stok = sayi(m.get("stok_adet")), sayi(m.get("min_stok"))
        if ana is None:
            eksik_master.append(sku)
            continue
        for kanal, d in kanal_listesi.items():
            if d["stok"] > ana:
                bulgular.append({"sku": sku, "kanal": kanal, "tur": "kanal_stogu_ana_stoktan_fazla", "ana_stok": ana,
                                 "kanal_stok": d["stok"], "onem": "yuksek",
                                 "aciklama": "Kanal ana stoktan fazla stok gösteriyor: stoksuz satış/iptal riski."})
            elif d["stok"] == 0 and ana > 0 and d["satista"] is not False:
                bulgular.append({"sku": sku, "kanal": kanal, "tur": "kanalda_tukenmis_ana_stok_var", "ana_stok": ana,
                                 "kanal_stok": 0, "onem": "orta",
                                 "aciklama": "Ana stokta ürün var ama bu kanalda stok 0: kayıp satış."})
            if min_stok is not None and ana <= min_stok and d["stok"] > 0 and d["satista"]:
                bulgular.append({"sku": sku, "kanal": kanal, "tur": "ana_stok_min_altinda_kanal_satista", "ana_stok": ana,
                                 "kanal_stok": d["stok"], "min_stok": min_stok, "onem": "orta",
                                 "aciklama": "Ana stok minimum eşiğin altında ama kanalda satışta."})
    return bulgular, sorted(eksik_master)


# ---------- listeleme / kapsam ----------

def listeleme_analizi(katalog, kanallar, ayar):
    b = ayar["baslik"]
    marka, bolge = [_anahtar(x) for x in b["marka_anahtarlari"]], [_anahtar(x) for x in b["bolge_anahtarlari"]]
    hedef = [k for k in (ayar["hedef_kanallar"] or list(kanallar)) if k in kanallar]
    var = {sku: set() for sku in katalog}
    sorunlar, katalogsuz = [], {}
    for kanal, v in kanallar.items():
        idx = eslestirme_indeksi(katalog, kanal)
        for u in v["urunler"]:
            if u.get("arsivli"):
                continue
            sku = eslestir(u, idx)
            if not sku:
                katalogsuz.setdefault(kanal, []).append(u.get("sku") or u.get("barkod"))
                continue
            var[sku].add(kanal)
            baslik, norm = u.get("baslik") or "", _anahtar(u.get("baslik"))
            eksikler = []
            if marka and not any(x in norm for x in marka):
                eksikler.append("marka_yok")
            if bolge and not any(x in norm for x in bolge):
                eksikler.append("bolge_yok")
            hacim = _anahtar(katalog[sku].get("hacim"))
            if hacim and hacim not in norm:
                eksikler.append("hacim_yok")
            if len(baslik) < b["min_uzunluk"]:
                eksikler.append("baslik_kisa")
            if len(baslik) > b["max_uzunluk"]:
                eksikler.append("baslik_uzun")
            if u.get("onayli") is False:
                eksikler.append("onaysiz")
            if u.get("satista") is False and u.get("onayli") is not False:
                eksikler.append("satista_degil")
            if eksikler:
                sorunlar.append({"sku": sku, "kanal": kanal, "baslik": baslik[:160], "sorunlar": eksikler,
                                 "ilk_hata": u.get("ilk_hata") or u.get("red_nedeni")})
    kapsam_bosluk = [{"sku": sku, "eksik_kanallar": sorted(set(hedef) - kanallar_)}
                     for sku, kanallar_ in var.items() if set(hedef) - kanallar_ and kanallar_]
    hic_yok = [sku for sku, k in var.items() if not k]
    return {"hedef_kanallar": hedef, "sorunlar": sorunlar, "kapsam_bosluk": kapsam_bosluk,
            "hicbir_kanalda_yok": hic_yok, "katalogda_olmayan": {k: v[:GORUNUR] for k, v in katalogsuz.items()}}


# ---------- fiyat karşılaştırması (kanallar arası) ----------

def fiyat_karsilastirma(katalog, kanallar, ayar):
    """Aynı ürünün kanallar arası satış fiyatı: en düşük ile en yüksek arası fark `fiyat_fark_esigi`ni aşanlar.
    Yalnız TL, satışta ve arşivsiz ürünler; eşleşme sku/kanal kodu/barkod."""
    esik = ayar.get("fiyat_fark_esigi", 0.15)
    tablo = {}
    for kanal, v in kanallar.items():
        idx = eslestirme_indeksi(katalog, kanal)
        for u in v["urunler"]:
            if u.get("arsivli") or not u.get("satis_fiyati") or u.get("satista") is False:
                continue
            if u.get("para_birimi") and u["para_birimi"] != ayar["para_birimi"]:
                continue
            sku = eslestir(u, idx)
            if sku:
                tablo.setdefault(sku, {})[kanal] = round(float(u["satis_fiyati"]), 2)
    sonuc = []
    for sku, f in tablo.items():
        if len(f) < 2:
            continue
        dusuk, yuksek = min(f, key=f.get), max(f, key=f.get)
        fark = (f[yuksek] - f[dusuk]) / f[dusuk]
        if fark > esik:
            sonuc.append({"sku": sku, "fiyatlar": f, "en_dusuk_kanal": dusuk, "en_yuksek_kanal": yuksek,
                          "fark_orani": round(fark, 3)})
    return sorted(sonuc, key=lambda x: x["fark_orani"], reverse=True)


# ---------- çalıştırma ----------

def calistir(dizin=None, veri_kok=None, katalog_yolu=None, ayar=None, simdi=None):
    dizin = dizin or CIKTI_DIZINI
    ayar = ayar or ayar_yukle()
    katalog = katalog_oku(katalog_yolu)
    kanallar = kanal_verisi(veri_kok)
    if not kanallar:
        raise BaglayiciHatasi("hiçbir kanalın urunler.json dosyası yok: önce bağlayıcıları çalıştır")
    marj = marj_analizi(katalog, kanallar, ayar)
    stok, ana_stok_eksik = stok_senkron(katalog, kanallar)
    liste = listeleme_analizi(katalog, kanallar, ayar)
    fiyat = fiyat_karsilastirma(katalog, kanallar, ayar)
    sira = lambda s: (s.get("net_marj_orani") if s.get("net_marj_orani") is not None else 9)  # noqa: E731
    durumlar = {}
    for s in marj:
        durumlar.setdefault(s["kanal"], {}).setdefault(s["durum"], 0)
        durumlar[s["kanal"]][s["durum"]] += 1
    eksik_komisyon = sorted({s["kanal"] for s in marj if "komisyon_orani" in s["eksik"]})
    eksik_maliyet = sorted({s["sku"] for s in marj if "birim_maliyet_tl" in s["eksik"] or "kdv_orani" in s["eksik"]})
    kargo_eksik = sorted({s["kanal"] for s in marj if s["durum"] == "kargo_eksik"})
    ozet = {
        "olusturma": (simdi or datetime.now()).isoformat(timespec="seconds"),
        "kanallar": sorted(kanallar), "katalog_urun_sayisi": len(katalog),
        "marj_durumlari": durumlar,
        "zarar_edenler": sorted([s for s in marj if s["durum"] == "zarar"], key=sira)[:GORUNUR],
        "dusuk_marjlilar": sorted([s for s in marj if s["durum"] == "dusuk"], key=sira)[:GORUNUR],
        "hedef_marjin_altinda": sorted([s for s in marj if s.get("hedef_fiyat") and s["fiyat"] < s["hedef_fiyat"]],
                                       key=sira)[:GORUNUR],
        "eksik_veri": {"komisyon_bilinmeyen_kanallar": eksik_komisyon, "kargo_tarifesi_eksik_kanallar": kargo_eksik,
                       "maliyet_ya_da_kdv_eksik_sku": eksik_maliyet, "ana_stok_bos_sku": ana_stok_eksik},
        "stok_bulgulari": stok[:GORUNUR * 2], "stok_bulgu_sayisi": len(stok),
        "fiyat_farki_buyuk": fiyat[:GORUNUR], "fiyat_farki_sayisi": len(fiyat), "fiyat_fark_esigi": ayar.get("fiyat_fark_esigi", 0.15),
        "listeleme_sorun_sayisi": len(liste["sorunlar"]), "kapsam_bosluk_sayisi": len(liste["kapsam_bosluk"]),
        "not": ("Tüm hesaplar kodla yapıldı; ajan rakam uydurmaz. Boş komisyon/kargo/maliyet için marj HESAPLANMAZ, "
                "'eksik veri' olarak raporlanır. Komisyon KDV mahsubu muhasebeyle doğrulanmalı."),
    }
    yazilan = [temel.yaz("marj.json", marj, dizin), temel.yaz("stok_senkron.json", stok, dizin),
               temel.yaz("listeleme.json", liste, dizin), temel.yaz("fiyat_karsilastirma.json", fiyat, dizin),
               temel.yaz("ozet.json", ozet, dizin)]
    return yazilan, ozet


def sema_goster(veri_kok=None):
    katalog = katalog_oku()
    sonuc = {"katalog_urun_sayisi": len(katalog), "kanallar": {}}
    for kanal, v in kanal_verisi(veri_kok).items():
        idx = eslestirme_indeksi(katalog, kanal)
        eslesen = sum(1 for u in v["urunler"] if eslestir(u, idx))
        sonuc["kanallar"][kanal] = {"urun": len(v["urunler"]), "katalogla_eslesen": eslesen,
                                    "siparis": len(v["siparisler"]),
                                    "komisyon_orani_olan_urun": sum(1 for u in v["urunler"] if oran(u.get("komisyon_orani")))}
    print(json.dumps(sonuc, ensure_ascii=False, indent=1))


def main():
    ap = argparse.ArgumentParser(description="Marj / stok senkronu / listeleme analizi (kodla)")
    ap.add_argument("--sema", action="store_true", help="kanal başına ürün sayısı ve katalog eşleşmesi (değer yok)")
    a = ap.parse_args()
    try:
        if a.sema:
            return sema_goster()
        yazilan, ozet = calistir()
    except BaglayiciHatasi as e:
        raise SystemExit(f"Analiz: {e}")
    for y in yazilan:
        print("yazıldı:", os.path.relpath(y, ortak.KOK))
    try:   # sipariş defterini de güncelle (karar defterinin ölçümü için geçmiş biriktirir)
        import oneriler
        print("sipariş defteri:", oneriler.defter_guncelle())
    except Exception as e:
        print(f"(sipariş defteri güncellenemedi: {type(e).__name__})")
    print(f"zarar: {len(ozet['zarar_edenler'])} · düşük marj: {len(ozet['dusuk_marjlilar'])} · "
          f"stok bulgusu: {ozet['stok_bulgu_sayisi']} · listeleme sorunu: {ozet['listeleme_sorun_sayisi']}")


if __name__ == "__main__":
    main()
