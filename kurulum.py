#!/usr/bin/env python3
"""Kurulum verisi düzenleyici: ürün maliyet/stok tablosu, marj varsayımları (veri/analiz.json) ve B2B politikası (veri/teklif.json). Yalnız stdlib.

CSV/JSON dosyasını elle düzenlemek yerine `on-yuz/kurulum.html` formundan girilir; bu modül DOĞRULAR ve yazar:
- Ürün tablosu yalnız izinli sütunlara yazar (maliyet, ambalaj, desi, ağırlık, ana stok, min stok, KDV, hacim, ambalaj türü); SKU ekleyemez/silemez,
  diğer sütunlara (barkod, kanal kodları, site fiyatı...) DOKUNMAZ. Hedef dosya `veri/urunler.local.csv`'dir (git'e girmez); yoksa yazılmaz.
- Her yazımdan önce eski dosya `veri/yedek/` altına zaman damgalı kopyalanır; yazım atomiktir (geçici dosya + replace).
- Sayılar doğrulanır (negatif/yanlış biçim reddedilir; "60,50" ve "60.50" kabul edilir); boş değer "bilinmiyor" demektir ve hücreyi boşaltır.
- Politika dosyalarında IBAN/hesap numarası benzeri metin reddedilir (teklif metinlerine yazılmaz).
"""
import csv
import json
import os
import re
import shutil
import sys
import threading
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ortak  # noqa: E402
import teklif  # noqa: E402
from baglayicilar import analiz as analiz_modulu, ithal, temel  # noqa: E402

KOK = ortak.KOK
KANALLAR = analiz_modulu.KANALLAR
DUZENLENEBILIR = {"birim_maliyet_tl": ("sayi", 0, None), "ambalaj_maliyet_tl": ("sayi", 0, None), "desi": ("sayi", 0, 1000), "agirlik_kg": ("sayi", 0, 1000),
                  "stok_adet": ("sayi", 0, 10_000_000), "min_stok": ("sayi", 0, 10_000_000), "kdv_orani": ("sayi", 0, 100),
                  "hacim": ("metin", 40), "ambalaj": ("metin", 40)}
_KILIT = threading.Lock()
_IBAN = re.compile(r"\bTR\s?\d{2}[\s\d]{15,}|\b\d{16,}\b", re.I)


class KurulumHatasi(Exception):
    pass


def _veri(kok=None):
    kok = kok or KOK
    return ortak.VERI_DIZINI if os.path.abspath(kok) == os.path.abspath(ortak.KOK) else os.path.join(kok, "veri")


def _yedekle(yol, kok=None):
    if os.path.isfile(yol):
        d = os.path.join(_veri(kok), "yedek")
        os.makedirs(d, exist_ok=True)
        shutil.copyfile(yol, os.path.join(d, f"{os.path.basename(yol)}.{datetime.now():%Y%m%d-%H%M%S}"))


def _atomik_yaz(yol, icerik):
    gecici = yol + ".tmp"
    with open(gecici, "w", encoding="utf-8", newline="") as f:
        f.write(icerik)
    os.replace(gecici, yol)


def sayi(deger, ad, alt=None, ust=None):
    """Boş -> None. '60,50' / '60.50' / 60 -> float. Alan adıyla hata verir."""
    if deger is None or (isinstance(deger, str) and not deger.strip()):
        return None
    if isinstance(deger, bool):
        raise KurulumHatasi(f"{ad}: sayı olmalı")
    if isinstance(deger, (int, float)):
        v = float(deger)
    else:
        s = str(deger).strip().replace("₺", "").replace("TL", "").replace(" ", "")
        if not re.fullmatch(r"-?\d+([.,]\d+)?", s):
            raise KurulumHatasi(f"{ad}: '{str(deger)[:20]}' geçerli bir sayı değil")
        v = float(s.replace(",", "."))
    if alt is not None and v < alt:
        raise KurulumHatasi(f"{ad}: en az {alt:g} olmalı")
    if ust is not None and v > ust:
        raise KurulumHatasi(f"{ad}: en çok {ust:g} olmalı")
    return v


def _bicim(v):
    return f"{int(v)}" if float(v).is_integer() else f"{round(v, 4):g}"


# ---------- ürün tablosu ----------

def katalog_yolu(kok=None):
    return os.path.join(_veri(kok), "urunler.local.csv")


def katalog_oku(kok=None):
    yol = katalog_yolu(kok)
    if not os.path.isfile(yol):
        raise KurulumHatasi("veri/urunler.local.csv yok: önce `python baglayicilar/site_xml.py --katalog` ile siteden ürünleri alın")
    with open(yol, encoding="utf-8-sig", newline="") as f:
        okuyucu = csv.DictReader(f)
        sutunlar = list(okuyucu.fieldnames or [])
        satirlar = [r for r in okuyucu if (r.get("sku") or "").strip()]
    return sutunlar, satirlar


def katalog_listele(kok=None):
    _, satirlar = katalog_oku(kok)
    alanlar = ("sku", "urun_adi", "kategori", "hacim", "ambalaj", "site_fiyat_tl", "birim_maliyet_tl", "ambalaj_maliyet_tl", "desi", "agirlik_kg", "stok_adet", "min_stok", "kdv_orani")
    return [{a: (r.get(a) or "") for a in alanlar} for r in satirlar]


def ajan_veri_ozeti(kok=None, maks=14000):
    """Ajan istemine eklenen, Kurulum'da girilen ürün verisinin düz metin özeti (EVREN yolu dosyaları kendisi okuyamaz).
    Dosya yoksa ya da hiçbir stok/maliyet girilmediyse '' döner. Boş alan 'YOK' yazılır: ajan tahmin etmez, eksik veri olarak raporlar."""
    try:
        satirlar = katalog_listele(kok)
    except (KurulumHatasi, OSError):
        return ""
    if not any((s.get("stok_adet") or s.get("birim_maliyet_tl")) for s in satirlar):
        return ""
    v = lambda x: (x or "").strip() or "YOK"
    eksik_maliyet = sum(1 for s in satirlar if not (s.get("birim_maliyet_tl") or "").strip())
    eksik_stok = sum(1 for s in satirlar if not (s.get("stok_adet") or "").strip())
    baslik = (f"Kaynak: Kurulum ekranında girilen değerler (en güncel, tek doğru kaynak). 'YOK' = girilmemiş: TAHMİN ETME, o rakama bağlı hesabı yapma, "
              f"çıktının başında 'Eksik veri' olarak listele. Toplam {len(satirlar)} ürün; maliyeti girilmemiş {eksik_maliyet}, stoğu girilmemiş {eksik_stok}.\n"
              "sku | ürün | site fiyatı TL | birim maliyet TL (KDV hariç) | ambalaj maliyet TL | stok adet | min stok | desi | KDV %")
    satir_metni = [" | ".join([s["sku"], (s.get("urun_adi") or "")[:60], v(s.get("site_fiyat_tl")), v(s.get("birim_maliyet_tl")), v(s.get("ambalaj_maliyet_tl")),
                               v(s.get("stok_adet")), v(s.get("min_stok")), v(s.get("desi")), v(s.get("kdv_orani"))]) for s in satirlar]
    govde, uzunluk = [], len(baslik)
    for sm in satir_metni:
        if uzunluk + len(sm) + 1 > maks:
            govde.append(f"… (+{len(satir_metni) - len(govde)} ürün sığmadı)")
            break
        govde.append(sm)
        uzunluk += len(sm) + 1
    return baslik + "\n" + "\n".join(govde)


def katalog_olustur(kok=None, istemci=None):
    """Siteden (herkese açık ürün XML'i) veri/urunler.local.csv'yi oluşturur/birleştirir: yeni SKU eklenir, mevcut satırda yalnız BOŞ
    hücreler dolar; maliyet, ambalaj, stok ve elle girilen değerler değişmez. Yazmadan önce eski dosya yedeklenir. Anahtar gerekmez."""
    from baglayicilar import site_xml
    with _KILIT:
        dizin = _veri(kok)
        yedek_yolu = os.path.join(dizin, site_xml.YEREL_KATALOG)
        _yedekle(yedek_yolu, kok)
        try:
            _, _, ozet = site_xml.calistir(istemci=istemci, dizin=os.path.join(dizin, "nidazeytin"), katalog_yaz=True, katalog_dizin=dizin)
        except temel.BaglayiciHatasi as e:
            raise KurulumHatasi(f"site ürün listesi alınamadı: {str(e)[:200]}") from e
        return {k: ozet[k] for k in ("eklenen", "guncellenen", "degismeyen", "toplam")}


_BASLIK_TAKMA = {
    "sku": "sku", "urunkodu": "sku", "stokkodu": "sku",
    "stok": "stok_adet", "stokadet": "stok_adet", "stokadedi": "stok_adet", "anastok": "stok_adet", "adet": "stok_adet",
    "minstok": "min_stok", "minimumstok": "min_stok",
    "maliyet": "birim_maliyet_tl", "birimmaliyet": "birim_maliyet_tl", "birimmaliyettl": "birim_maliyet_tl",
    "ambalaj": "ambalaj_maliyet_tl", "ambalajmaliyet": "ambalaj_maliyet_tl", "ambalajmaliyettl": "ambalaj_maliyet_tl",
    "desi": "desi", "agirlik": "agirlik_kg", "agirlikkg": "agirlik_kg", "kdv": "kdv_orani", "kdvorani": "kdv_orani",
}
_TR = str.maketrans("ıİğĞüÜşŞöÖçÇ", "iigguussoocc")


def _baslik_anahtar(s):
    return re.sub(r"[^a-z0-9]", "", str(s).translate(_TR).lower())


def toplu_coz(metin, kok=None):
    """Excel'den yapıştırılan tabloyu (sekme ya da ';' ayraçlı, ilk satır başlık) ürün değişikliklerine çevirir. YAZMAZ.
    Döner: {"degisiklikler": [{"sku":..., alan: değer}], "bilinmeyen_sku": [...], "uyarilar": [...]}. Anahtar sütun SKU'dur."""
    metin = str(metin or "").replace("\r", "")
    satirlar = [s for s in metin.split("\n") if s.strip()]
    if len(satirlar) < 2:
        raise KurulumHatasi("başlık satırı ve en az bir veri satırı yapıştırın")
    if len(satirlar) > 2001:
        raise KurulumHatasi("en çok 2000 satır")
    ayrac = "\t" if "\t" in satirlar[0] else ";"
    if ayrac not in satirlar[0]:
        raise KurulumHatasi("sütunlar sekme (Excel'den yapıştırma) ya da ';' ile ayrılmalı")
    basliklar = [_BASLIK_TAKMA.get(_baslik_anahtar(b)) for b in satirlar[0].split(ayrac)]
    if "sku" not in basliklar:
        raise KurulumHatasi("ilk satırda 'SKU' başlığı olmalı")
    alanlar = [b for b in basliklar if b and b != "sku"]
    if not alanlar:
        raise KurulumHatasi("tanınan değer sütunu yok (stok, maliyet, ambalaj, desi, min stok, kdv, ağırlık)")
    _, kayitlar = katalog_oku(kok)
    var = {r["sku"] for r in kayitlar}
    degisiklikler, bilinmeyen, uyarilar = {}, [], []
    for no, satir in enumerate(satirlar[1:], start=2):
        hucre = satir.split(ayrac)
        d = dict(zip(basliklar, hucre))
        sku = (d.get("sku") or "").strip()
        if sku not in var:
            bilinmeyen.append(sku[:40] or f"(satır {no})")
            continue
        for alan, ham in zip(basliklar, hucre):
            if not alan or alan == "sku" or not ham.strip():
                continue                      # boş hücre mevcut değeri silmez
            try:
                kural = DUZENLENEBILIR[alan]
                v = sayi(ham, f"{sku} / {alan}", kural[1], kural[2])
            except KurulumHatasi as e:
                uyarilar.append(str(e))
                continue
            degisiklikler.setdefault(sku, {"sku": sku})[alan] = _bicim(v)
    return {"degisiklikler": list(degisiklikler.values()), "bilinmeyen_sku": bilinmeyen[:50], "uyarilar": uyarilar[:50]}


def katalog_guncelle(degisiklikler, kok=None):
    """degisiklikler: [{"sku": "...", "birim_maliyet_tl": "60,5", ...}]. Yalnız DUZENLENEBILIR sütunlar; bilinmeyen SKU/sütun hata. Döner: {"guncellenen_satir", "guncellenen_hucre"}."""
    if not isinstance(degisiklikler, list) or not degisiklikler:
        raise KurulumHatasi("satirlar boş olamaz")
    if len(degisiklikler) > 2000:
        raise KurulumHatasi("tek istekte en çok 2000 satır")
    with _KILIT:
        sutunlar, satirlar = katalog_oku(kok)
        indeks = {r["sku"]: r for r in satirlar}
        yeni = {}
        for d in degisiklikler:
            if not isinstance(d, dict) or not isinstance(d.get("sku"), str) or d["sku"] not in indeks:
                raise KurulumHatasi(f"bilinmeyen SKU: {str(d.get('sku') if isinstance(d, dict) else d)[:40]}")
            guncel = {}
            for alan, deger in d.items():
                if alan == "sku":
                    continue
                kural = DUZENLENEBILIR.get(alan)
                if kural is None:
                    raise KurulumHatasi(f"{d['sku']}: '{alan}' sütunu düzenlenemez")
                if alan not in sutunlar:
                    raise KurulumHatasi(f"{d['sku']}: dosyada '{alan}' sütunu yok")
                ad = f"{d['sku']} / {alan}"
                if kural[0] == "sayi":
                    v = sayi(deger, ad, kural[1], kural[2])
                    guncel[alan] = "" if v is None else _bicim(v)
                else:
                    t = str(deger or "").strip()
                    if len(t) > kural[1]:
                        raise KurulumHatasi(f"{ad}: en çok {kural[1]} karakter")
                    guncel[alan] = t
            yeni[d["sku"]] = {**yeni.get(d["sku"], {}), **guncel}
        hucre = satir = 0
        for sku, guncel in yeni.items():
            degisti = False
            for alan, v in guncel.items():
                if indeks[sku].get(alan, "") != v:
                    indeks[sku][alan] = v
                    hucre += 1
                    degisti = True
            satir += degisti
        if hucre:
            _yedekle(katalog_yolu(kok), kok)
            tam = {r["sku"]: r for r in satirlar}
            # dosyadaki tüm satırları (SKU'suz satırlar dahil) koruyarak yeniden yaz
            with open(katalog_yolu(kok), encoding="utf-8-sig", newline="") as f:
                tum = list(csv.DictReader(f))
            for r in tum:
                if r.get("sku") in tam:
                    r.update({a: tam[r["sku"]].get(a, "") for a in DUZENLENEBILIR if a in sutunlar})
            gecici = katalog_yolu(kok) + ".tmp"
            with open(gecici, "w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=sutunlar, extrasaction="ignore")
                w.writeheader()
                w.writerows(tum)
            os.replace(gecici, katalog_yolu(kok))
        return {"guncellenen_satir": satir, "guncellenen_hucre": hucre}


# ---------- marj varsayımları (veri/analiz.json) ----------

def analiz_yolu(kok=None):
    return os.path.join(_veri(kok), "analiz.json")


def _json_oku(yol):
    try:
        with open(yol, encoding="utf-8") as f:
            v = json.load(f)
        return v if isinstance(v, dict) else {}
    except (OSError, ValueError):
        return {}


def analiz_oku(kok=None):
    a = _json_oku(analiz_yolu(kok))
    v = analiz_modulu.VARSAYILAN
    return {"var": os.path.isfile(analiz_yolu(kok)), "kanallar": list(KANALLAR), "hedef_marj": a.get("hedef_marj", v["hedef_marj"]),
            "min_marj": a.get("min_marj", v["min_marj"]), "fiyat_fark_esigi": a.get("fiyat_fark_esigi", v["fiyat_fark_esigi"]),
            "komisyon_orani": a.get("komisyon_orani") or {}, "kargo_tarifesi": a.get("kargo_tarifesi") or {}, "reklam_payi": a.get("reklam_payi") or {},
            "siparis_basi_tl": a.get("siparis_basi_tl") or {}}


def _kanal_sozlugu(veri, ad, alt, ust, yuzde=False):
    sonuc = {}
    for kanal, deger in (veri or {}).items():
        if kanal not in KANALLAR:
            raise KurulumHatasi(f"{ad}: bilinmeyen kanal '{str(kanal)[:20]}'")
        v = sayi(deger, f"{ad}/{kanal}", alt, ust)
        if v is not None:
            sonuc[kanal] = v
    return sonuc


def tarife_dogrula(liste, ad):
    """[[desi_max, tl], ...] -> artan desi sırasında, çift desi yok."""
    if liste in (None, "", []):
        return []
    if not isinstance(liste, list) or len(liste) > 15:
        raise KurulumHatasi(f"{ad}: en çok 15 basamaklı liste olmalı")
    sonuc = []
    for k in liste:
        if not isinstance(k, (list, tuple)) or len(k) != 2:
            raise KurulumHatasi(f"{ad}: her basamak [desi, TL] olmalı")
        desi, tl = sayi(k[0], f"{ad} desi", 0.01, 10000), sayi(k[1], f"{ad} TL", 0, 100000)
        if desi is None or tl is None:
            raise KurulumHatasi(f"{ad}: desi ve TL dolu olmalı")
        sonuc.append([desi, tl])
    sonuc.sort(key=lambda x: x[0])
    if len({x[0] for x in sonuc}) != len(sonuc):
        raise KurulumHatasi(f"{ad}: aynı desi iki kez yazılmış")
    return sonuc


def analiz_yaz(veri, kok=None):
    if not isinstance(veri, dict):
        raise KurulumHatasi("gövde nesne olmalı")
    with _KILIT:
        mevcut = _json_oku(analiz_yolu(kok))
        hedef = sayi(veri.get("hedef_marj"), "hedef_marj (oran)", 0, 0.9)
        asgari = sayi(veri.get("min_marj"), "min_marj (oran)", 0, 0.9)
        esik = sayi(veri.get("fiyat_fark_esigi"), "fiyat_fark_esigi (oran)", 0.01, 1)
        hedef = mevcut.get("hedef_marj", analiz_modulu.VARSAYILAN["hedef_marj"]) if hedef is None else hedef
        asgari = mevcut.get("min_marj", analiz_modulu.VARSAYILAN["min_marj"]) if asgari is None else asgari
        if asgari > hedef:
            raise KurulumHatasi("min_marj hedef_marj'dan büyük olamaz")
        yeni = {**mevcut, "hedef_marj": hedef, "min_marj": asgari,
                "fiyat_fark_esigi": mevcut.get("fiyat_fark_esigi", 0.15) if esik is None else esik,
                "komisyon_orani": _kanal_sozlugu(veri.get("komisyon_orani"), "komisyon_orani (%)", 0, 100),
                "reklam_payi": _kanal_sozlugu(veri.get("reklam_payi"), "reklam_payi (%)", 0, 100),
                "siparis_basi_tl": _kanal_sozlugu(veri.get("siparis_basi_tl"), "siparis_basi_tl", 0, 10000),
                "kargo_tarifesi": {}}
        for kanal, liste in (veri.get("kargo_tarifesi") or {}).items():
            if kanal not in KANALLAR:
                raise KurulumHatasi(f"kargo_tarifesi: bilinmeyen kanal '{str(kanal)[:20]}'")
            t = tarife_dogrula(liste, f"kargo_tarifesi/{kanal}")
            if t:
                yeni["kargo_tarifesi"][kanal] = t
        yol = analiz_yolu(kok)
        _yedekle(yol, kok)
        os.makedirs(os.path.dirname(yol), exist_ok=True)
        _atomik_yaz(yol, json.dumps(yeni, ensure_ascii=False, indent=2) + "\n")
        return analiz_oku(kok)


# ---------- B2B politikası (veri/teklif.json) ----------

def teklif_yolu(kok=None):
    return os.path.join(_veri(kok), "teklif.json")


def teklif_oku(kok=None):
    t = _json_oku(teklif_yolu(kok))
    return {"var": os.path.isfile(teklif_yolu(kok)), "hedef_marj_b2b": t.get("hedef_marj_b2b"), "min_marj_b2b": t.get("min_marj_b2b"),
            "kademeler": t.get("kademeler") or [{"min_adet": 1, "iskonto": 0.0}], "fiyat_listesi": t.get("fiyat_listesi") or {},
            "kargo": t.get("kargo") or {}, "gecerlilik_gun": t.get("gecerlilik_gun", 15), "teslim": t.get("teslim", ""), "odeme": t.get("odeme", ""),
            "dipnot": t.get("dipnot", ""), "sirket": t.get("sirket") or {}}


def _metin(deger, ad, maks=300):
    t = str(deger or "").strip()
    if len(t) > maks:
        raise KurulumHatasi(f"{ad}: en çok {maks} karakter")
    if _IBAN.search(t):
        raise KurulumHatasi(f"{ad}: IBAN/hesap numarası benzeri metin yazılamaz (teklife hesap bilgisi konmaz)")
    return t


def teklif_yaz(veri, kok=None):
    if not isinstance(veri, dict):
        raise KurulumHatasi("gövde nesne olmalı")
    with _KILIT:
        mevcut = _json_oku(teklif_yolu(kok))
        hedef = sayi(veri.get("hedef_marj_b2b"), "hedef_marj_b2b (oran)", 0, 0.9)
        asgari = sayi(veri.get("min_marj_b2b"), "min_marj_b2b (oran)", 0, 0.9)
        if hedef is None or asgari is None:
            raise KurulumHatasi("hedef_marj_b2b ve min_marj_b2b zorunlu (tahmin edilmez)")
        if asgari > hedef:
            raise KurulumHatasi("min_marj_b2b hedef_marj_b2b'den büyük olamaz")
        kademeler = []
        for k in veri.get("kademeler") or [{"min_adet": 1, "iskonto": 0}]:
            adet = sayi(k.get("min_adet") if isinstance(k, dict) else None, "kademe adet", 1, 1_000_000)
            isk = sayi(k.get("iskonto") if isinstance(k, dict) else None, "kademe iskonto (oran)", 0, 0.5)
            if adet is None or isk is None:
                raise KurulumHatasi("kademe: min_adet ve iskonto dolu olmalı")
            kademeler.append({"min_adet": int(adet), "iskonto": isk})
        if len({k["min_adet"] for k in kademeler}) != len(kademeler):
            raise KurulumHatasi("kademeler: aynı adet iki kez yazılmış")
        kademeler.sort(key=lambda k: k["min_adet"])
        kg = veri.get("kargo") or {}
        kargo = {"kdv_orani": sayi(kg.get("kdv_orani", 20), "kargo KDV (%)", 0, 100) if kg.get("kdv_orani") not in (None, "") else 20.0, "tarife": tarife_dogrula(kg.get("tarife"), "kargo tarifesi"),
                 "ucretsiz_esik_tl": sayi(kg.get("ucretsiz_esik_tl"), "ücretsiz kargo eşiği", 0, 100_000_000), "aciklama": _metin(kg.get("aciklama"), "kargo açıklaması")}
        fiyat_listesi = {}
        for sku, f in (veri.get("fiyat_listesi") or {}).items():
            v = sayi(f, f"fiyat_listesi/{str(sku)[:30]}", 0.01, 10_000_000)
            if v is not None:
                fiyat_listesi[str(sku)[:60]] = v
        sirket = {k: _metin((veri.get("sirket") or {}).get(k), f"sirket/{k}", 120) for k in ("unvan", "marka", "eposta", "telefon", "web")}
        yeni = {**mevcut, "hedef_marj_b2b": hedef, "min_marj_b2b": asgari, "kademeler": kademeler, "fiyat_listesi": fiyat_listesi, "kargo": kargo,
                "gecerlilik_gun": int(sayi(veri.get("gecerlilik_gun", 15), "geçerlilik (gün)", 1, 90) or 15), "teslim": _metin(veri.get("teslim"), "teslim"),
                "odeme": _metin(veri.get("odeme"), "ödeme"), "dipnot": _metin(veri.get("dipnot"), "dipnot"), "sirket": sirket}
        yol = teklif_yolu(kok)
        gecici = yol + ".dogrula"
        os.makedirs(os.path.dirname(yol), exist_ok=True)
        _atomik_yaz(gecici, json.dumps(yeni, ensure_ascii=False, indent=2) + "\n")
        try:
            teklif.ayar_yukle(gecici)                       # teklif sisteminin kendi doğrulaması
        except teklif.TeklifHatasi as e:
            os.remove(gecici)
            raise KurulumHatasi(str(e)) from e
        _yedekle(yol, kok)
        os.replace(gecici, yol)
        return teklif_oku(kok)
