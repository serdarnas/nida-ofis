#!/usr/bin/env python3
"""Karar defteri (Faz 4): öneri -> onay -> uygulandı -> ölçüm -> öğrenme. Yalnız stdlib, model YOK.

Akış (ajanlar canlı mağazaya YAZMAZ; uygulayan kullanıcıdır):
  1. Ajan çıktısının sonundaki `<oneriler>[...]</oneriler>` bloğu (yoksa tek "genel" kayıt) deftere `bekliyor` düşer.
  2. Kullanıcı `kararlar.html` (ya da API) ile onaylar / reddeder / düzenler.
  3. Onaylananı kendisi panelde uygular ve "uyguladım" der: o günün TABAN ölçümü (satış, ciro, marj) kaydedilir.
  4. `olcum_gun` (varsayılan 14) gün sonra kod, sipariş defterinden öncesi/sonrası satış hızını karşılaştırır, sonucu
     kaydeder ve ilgili ajanın hafızasına yazar (neyin işe yaradığı bilgisi sonraki koşulara girer).
  Ölçüm NEDENSELLİK iddia etmez: mevsim, kampanya ve fiyat dışı etkenler kontrol edilmez; sonuç "belirti"dir.

Dosyalar (git'e girmez, `durum/`): oneriler.json, siparis_defteri.json.
Sipariş defteri: bağlayıcı çıktılarından (`veri/<kanal>/siparisler.json`) tekilleştirilmiş sipariş kaydı (müşteri verisi
YOK: yalnız kanal, tarih, durum, SKU/adet/tutar). 14 günlük çekimler üst üste biner; defter bunları birleştirip geçmiş biriktirir.

python oneriler.py --defter | --olc | --liste | --aylik [YYYY-AA]
"""
import argparse
import json
import os
import re
import secrets
import sys
import threading
from contextlib import contextmanager
from datetime import date, datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ortak  # noqa: E402

KANALLAR = ("trendyol", "hepsiburada", "n11", "pazarama", "pttavm", "akilliesnaf", "amazon", "ozon", "temu", "nidazeytin")
TURLER = ("fiyat", "stok", "listeleme", "kampanya", "icerik", "reklam", "diger", "genel")
DURUMLAR = ("bekliyor", "onaylandi", "reddedildi", "uygulandi", "olculdu", "iptal")
GECIS = {"bekliyor": {"onaylandi", "reddedildi", "iptal"}, "onaylandi": {"uygulandi", "reddedildi", "bekliyor", "iptal"},
         "reddedildi": {"bekliyor"}, "uygulandi": {"onaylandi", "iptal"}, "olculdu": set(), "iptal": set()}
ONERI_DESENI = re.compile(r"<oneriler>(.*?)</oneriler>", re.S)
ID_DESENI = re.compile(r"^o-\d{8}-\d{6}-[0-9a-f]{4}$")
OLCUM_GUN = 14
ESIK = 0.10                    # ±%10 altı "belirsiz"
MIN_KAPSAM_GUN = 3             # taban penceresinde en az bu kadar günlük veri yoksa ölçüm yapılmaz
MAKS_ONERI_KOSU = 5
_KILIT = threading.Lock()


def _yol(ad, dizin=None):
    return os.path.join(dizin or ortak.DURUM_DIZINI, ad)


@contextmanager
def _kilitli(dizin=None):
    d = dizin or ortak.DURUM_DIZINI
    os.makedirs(d, exist_ok=True)
    with _KILIT:
        with open(_yol("oneriler.lock", d), "a") as f:
            with ortak.dosya_kilidi(f):
                yield


def _oku(ad, dizin=None, varsayilan=None):
    try:
        with open(_yol(ad, dizin), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return varsayilan


def _yaz(ad, veri, dizin=None):
    os.makedirs(dizin or ortak.DURUM_DIZINI, exist_ok=True)
    yol = _yol(ad, dizin)
    gecici = yol + ".tmp"
    with open(gecici, "w", encoding="utf-8") as f:
        json.dump(veri, f, ensure_ascii=False, indent=1)
    os.replace(gecici, yol)


def tarih_coz(x):
    from baglayicilar import finans
    return finans.tarih_coz(x)


# ---------- öneri defteri ----------

def liste(dizin=None):
    return (_oku("oneriler.json", dizin, {}) or {}).get("oneriler", [])


def _normalize(o, ajan, kosu_id, cikti, simdi):
    if not isinstance(o, dict) or not str(o.get("baslik") or "").strip():
        return None
    tur = o.get("tur") if o.get("tur") in TURLER else "diger"
    kanal = o.get("kanal") if o.get("kanal") in KANALLAR else None
    sku = [str(s)[:60] for s in (o.get("sku") if isinstance(o.get("sku"), list) else []) if str(s).strip()][:20]
    return {"id": f"o-{simdi:%Y%m%d-%H%M%S}-{secrets.token_hex(2)}", "ajan": ajan, "kosu_id": kosu_id,
            "olusturma": simdi.isoformat(timespec="seconds"), "baslik": str(o["baslik"]).strip()[:140], "tur": tur,
            "kanal": kanal, "sku": sku, "beklenen_etki": str(o.get("beklenen_etki") or "")[:300], "cikti": cikti,
            "durum": "bekliyor", "karar": None, "uygulama": None, "olcum": None}


def kaydet(ajan, kosu_id, oneriler, cikti=None, simdi=None, dizin=None):
    simdi = simdi or datetime.now()
    yeni = []
    with _kilitli(dizin):
        veri = _oku("oneriler.json", dizin, {}) or {}
        kayit = veri.setdefault("oneriler", [])
        var = {(k["kosu_id"], k["baslik"]) for k in kayit}
        for o in (oneriler or [])[:MAKS_ONERI_KOSU]:
            n = _normalize(o, ajan, kosu_id, cikti, simdi)
            if n and (kosu_id, n["baslik"]) not in var:
                kayit.append(n)
                yeni.append(n["id"])
        veri["surum"] = 1
        _yaz("oneriler.json", veri, dizin)
    return yeni


def cikti_kaydi(ajan, kosu_id, metin, cikti=None, simdi=None, dizin=None):
    """Ajan çıktısından <oneriler> bloğunu ayırır, deftere yazar. (temiz_metin, [id]) döner. Blok yoksa/bozuksa tek 'genel' kayıt."""
    m = ONERI_DESENI.search(metin or "")
    liste_ = []
    if m:
        try:
            ham = json.loads(m.group(1).strip())
            liste_ = ham if isinstance(ham, list) else []
        except ValueError:
            liste_ = []
    temiz = ONERI_DESENI.sub("", metin or "").strip()
    if not liste_:
        ilk = next((s.strip("# ").strip() for s in temiz.splitlines() if s.strip()), "çıktı")
        liste_ = [{"baslik": f"Gözden geçir: {ilk}"[:140], "tur": "genel"}]
    return temiz, kaydet(ajan, kosu_id, liste_, cikti, simdi, dizin)


def _bul(kayit, oid):
    for k in kayit:
        if k["id"] == oid:
            return k
    raise KeyError("öneri bulunamadı")


def karar(oid, yeni, not_=None, baslik=None, beklenen_etki=None, simdi=None, dizin=None):
    """yeni: onayla | reddet | ac (reddedileni/onaylananı bekliyor'a al) | iptal. Düzenleme alanları isteğe bağlı."""
    esle = {"onayla": "onaylandi", "reddet": "reddedildi", "ac": "bekliyor", "iptal": "iptal"}
    if yeni not in esle:
        raise ValueError("karar: onayla | reddet | ac | iptal")
    simdi = simdi or datetime.now()
    with _kilitli(dizin):
        veri = _oku("oneriler.json", dizin, {}) or {}
        o = _bul(veri.get("oneriler", []), oid)
        if esle[yeni] not in GECIS[o["durum"]] and esle[yeni] != o["durum"]:
            raise ValueError(f"{o['durum']} durumundan {esle[yeni]} durumuna geçilemez")
        if baslik is not None and str(baslik).strip():
            o["baslik"] = str(baslik).strip()[:140]
        if beklenen_etki is not None:
            o["beklenen_etki"] = str(beklenen_etki)[:300]
        o["durum"] = esle[yeni]
        o["karar"] = {"zaman": simdi.isoformat(timespec="seconds"), "not": (str(not_)[:500] if not_ else None)}
        _yaz("oneriler.json", veri, dizin)
        return o


def uygulandi(oid, tarih=None, not_=None, simdi=None, dizin=None, veri_kok=None, defter=None):
    simdi = simdi or datetime.now()
    gun = (tarih_coz(tarih) if tarih else None) or simdi.date()
    if gun > simdi.date():
        raise ValueError("uygulama tarihi gelecekte olamaz")
    defter = defter if defter is not None else defter_oku(dizin)
    with _kilitli(dizin):
        veri = _oku("oneriler.json", dizin, {}) or {}
        o = _bul(veri.get("oneriler", []), oid)
        if o["durum"] != "onaylandi":
            raise ValueError("yalnız onaylanmış öneri 'uygulandı' yapılabilir")
        o["durum"] = "uygulandi"
        o["uygulama"] = {"tarih": gun.isoformat(), "not": (str(not_)[:500] if not_ else None),
                         "taban": taban_olc(o, gun, defter, veri_kok)}
        _yaz("oneriler.json", veri, dizin)
        return o


# ---------- sipariş defteri ----------

def defter_oku(dizin=None):
    d = _oku("siparis_defteri.json", dizin, {}) or {}
    d.setdefault("siparisler", {})
    d.setdefault("kapsam_baslangic", {})
    return d


def _iptal(d):
    t = re.sub(r"[^a-z]", "", str(d or "").lower().translate(str.maketrans("ıİşŞğĞüÜöÖçÇ", "iissgguuoocc")))
    return any(k in t for k in ("cancel", "iptal", "unsupplied", "unfulfillable"))


def _iade(d):
    t = re.sub(r"[^a-z]", "", str(d or "").lower().translate(str.maketrans("ıİşŞğĞüÜöÖçÇ", "iissgguuoocc")))
    return any(k in t for k in ("return", "iade", "refund"))


def defter_guncelle(dizin=None, veri_kok=None, katalog=None):
    """veri/<kanal>/siparisler.json -> durum/siparis_defteri.json (tekilleştirir, durum değişimini günceller)."""
    from baglayicilar import analiz
    kok = veri_kok or analiz.VERI_KOK
    try:
        katalog = katalog if katalog is not None else analiz.katalog_oku()
    except Exception:
        katalog = {}
    sayac = {"eklenen": 0, "guncellenen": 0, "tarihsiz": 0}
    with _kilitli(dizin):
        defter = defter_oku(dizin)
        for kanal in KANALLAR:
            sip = _oku_yol(os.path.join(kok, kanal, "siparisler.json"))
            if not isinstance(sip, list):
                continue
            idx = analiz.eslestirme_indeksi(katalog, kanal) if katalog else {}
            for p in sip:
                t = tarih_coz(p.get("tarih"))
                if t is None:
                    sayac["tarihsiz"] += 1
                    continue
                anahtar = f"{kanal}:{p.get('paket_id') or p.get('siparis_no')}"
                satirlar = []
                for s in p.get("satirlar", []):
                    eslesen = analiz.eslestir({"sku": s.get("sku"), "barkod": s.get("barkod")}, idx) if idx else None
                    satirlar.append([eslesen or s.get("sku") or s.get("barkod") or "?", int(s.get("adet") or 0),
                                     round(float(s.get("tutar") or 0), 2)])
                kayit = {"k": kanal, "t": t.isoformat(), "d": p.get("durum"), "tutar": round(float(p.get("odenen_tutar") or 0), 2),
                         "s": satirlar}
                sayac["guncellenen" if anahtar in defter["siparisler"] else "eklenen"] += 1
                defter["siparisler"][anahtar] = kayit
                bas = defter["kapsam_baslangic"].get(kanal)
                if bas is None or t.isoformat() < bas:
                    defter["kapsam_baslangic"][kanal] = t.isoformat()
        _yaz("siparis_defteri.json", defter, dizin)
    return sayac


def _oku_yol(yol):
    try:
        with open(yol, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def satis_penceresi(defter, kanal, skular, bas, bit):
    """[bas, bit) aralığında GEÇERLİ satış (iptal/iade hariç). skular boşsa kanalın tamamı. kapsam: veri olan gün sayısı."""
    kapsam_bas = tarih_coz(defter["kapsam_baslangic"].get(kanal))
    sonuc = {"adet": 0, "ciro": 0.0, "siparis": 0, "iptal_siparis": 0, "gun": 0}
    if kapsam_bas is None:
        return sonuc
    etkin_bas = max(bas, kapsam_bas)
    sonuc["gun"] = max((bit - etkin_bas).days, 0)
    kume = set(skular or [])
    for s in defter["siparisler"].values():
        if s["k"] != kanal:
            continue
        t = date.fromisoformat(s["t"])
        if not (etkin_bas <= t < bit):
            continue
        satirlar = [x for x in s["s"] if not kume or x[0] in kume]
        if not satirlar:
            continue
        if _iptal(s["d"]):
            sonuc["iptal_siparis"] += 1
        elif not _iade(s["d"]):
            sonuc["siparis"] += 1
            sonuc["adet"] += sum(x[1] for x in satirlar)
            sonuc["ciro"] += sum(x[2] for x in satirlar)
    sonuc["ciro"] = round(sonuc["ciro"], 2)
    return sonuc


# ---------- ölçüm ----------

def _marj_durumu(o, veri_kok):
    from baglayicilar import analiz
    marj = _oku_yol(os.path.join(veri_kok or analiz.VERI_KOK, "analiz", "marj.json")) or []
    kume = set(o.get("sku") or [])
    sec = [m for m in marj if m.get("kanal") == o.get("kanal") and (not kume or m.get("sku") in kume)]
    return [{"sku": m["sku"], "fiyat": m.get("fiyat"), "net_marj_orani": m.get("net_marj_orani"), "durum": m.get("durum")}
            for m in sec][:20]


def taban_olc(o, gun, defter, veri_kok=None, olcum_gun=OLCUM_GUN):
    if not o.get("kanal"):
        return {"olculebilir": False, "neden": "öneride kanal yok (genel öneri)"}
    pencere = satis_penceresi(defter, o["kanal"], o.get("sku"), gun - timedelta(days=olcum_gun), gun)
    return {"olculebilir": True, "pencere_gun": olcum_gun, **pencere, "marj": _marj_durumu(o, veri_kok)}


def _hiz(p):
    g = max(p["gun"], 1)
    return {"adet_gunluk": round(p["adet"] / g, 3), "ciro_gunluk": round(p["ciro"] / g, 2)}


def olc(o, simdi, defter, veri_kok=None, olcum_gun=OLCUM_GUN):
    """Vadesi gelen bir 'uygulandi' önerisi için öncesi/sonrası. None: henüz vadesi gelmedi."""
    gun = date.fromisoformat(o["uygulama"]["tarih"])
    taban = o["uygulama"].get("taban") or {}
    if (simdi.date() - gun).days < olcum_gun:
        return None
    if not taban.get("olculebilir"):
        return {"hukum": "olculemez", "not": taban.get("neden", "taban alınamadı"), "gun": olcum_gun}
    sonra = satis_penceresi(defter, o["kanal"], o.get("sku"), gun, gun + timedelta(days=olcum_gun))
    once = {k: taban[k] for k in ("adet", "ciro", "siparis", "iptal_siparis", "gun")}
    if once["gun"] < MIN_KAPSAM_GUN or sonra["gun"] < MIN_KAPSAM_GUN:
        return {"hukum": "yetersiz_veri", "once": once, "sonra": sonra, "gun": olcum_gun,
                "not": f"Sipariş defteri yetersiz (önce {once['gun']} gün, sonra {sonra['gun']} gün veri)."}
    h0, h1 = _hiz(once), _hiz(sonra)
    marj_sonra = _marj_durumu(o, veri_kok)
    if h0["adet_gunluk"] == 0 and h1["adet_gunluk"] == 0:
        hukum, degisim = "veri_yok", None
    elif h0["adet_gunluk"] == 0:
        hukum, degisim = "iyilesti", None            # sıfırdan satışa
    else:
        degisim = round((h1["adet_gunluk"] - h0["adet_gunluk"]) / h0["adet_gunluk"], 3)
        hukum = "iyilesti" if degisim >= ESIK else ("kotulesti" if degisim <= -ESIK else "belirsiz")
    return {"hukum": hukum, "gun": olcum_gun, "once": {**once, **h0}, "sonra": {**sonra, **h1},
            "adet_degisim_orani": degisim, "marj_once": taban.get("marj"), "marj_sonra": marj_sonra,
            "not": "Belirti, kanıt değil: mevsim, kampanya ve fiyat dışı etkenler kontrol edilmedi."}


def hafizaya_yaz(ajan, metin, simdi):
    os.makedirs(ortak.HAFIZA_DIZINI, exist_ok=True)
    with open(os.path.join(ortak.HAFIZA_DIZINI, f"{ajan}.md"), "a", encoding="utf-8") as f:
        f.write(f"\n- [{simdi:%Y-%m-%d}] {metin[:ortak.MAKS_HAFIZA_EKI]}")


def _ogrenme_metni(o, s):
    if s["hukum"] in ("olculemez", "yetersiz_veri", "veri_yok"):
        return None
    d = s.get("adet_degisim_orani")
    degisim = "sıfırdan satış başladı" if d is None else f"satış hızı %{d * 100:+.0f}"
    return (f"Ölçülmüş sonuç [{o['id']}]: «{o['baslik']}» ({o['tur']}, {o['kanal']}) kullanıcı tarafından uygulandı; "
            f"{s['gun']} günde {degisim} → {s['hukum']}. (Belirti, nedensellik değil.) Benzer önerilerde bunu hesaba kat.")


def olcum_calistir(simdi=None, dizin=None, veri_kok=None, hafizaya=True):
    simdi = simdi or datetime.now()
    biten = []
    defter = defter_oku(dizin)
    with _kilitli(dizin):
        veri = _oku("oneriler.json", dizin, {}) or {}
        for o in veri.get("oneriler", []):
            if o["durum"] != "uygulandi":
                continue
            s = olc(o, simdi, defter, veri_kok)
            if s is None:
                continue
            s["zaman"] = simdi.isoformat(timespec="seconds")
            o["olcum"], o["durum"] = s, "olculdu"
            metin = _ogrenme_metni(o, s)
            if hafizaya and metin:
                hafizaya_yaz(o["ajan"], metin, simdi)
            biten.append(o["id"])
        if biten:
            _yaz("oneriler.json", veri, dizin)
    return biten


def karne(oneriler=None, dizin=None):
    oneriler = oneriler if oneriler is not None else liste(dizin)
    k = {}
    for o in oneriler:
        a = k.setdefault(o["ajan"], {"onerilen": 0, "onaylanan": 0, "reddedilen": 0, "uygulanan": 0, "olculen": 0,
                                     "iyilesti": 0, "kotulesti": 0, "belirsiz": 0})
        a["onerilen"] += 1
        a["reddedilen"] += o["durum"] == "reddedildi"
        if o["durum"] in ("onaylandi", "uygulandi", "olculdu"):
            a["onaylanan"] += 1
        if o["durum"] in ("uygulandi", "olculdu"):
            a["uygulanan"] += 1
        if o["durum"] == "olculdu" and o["olcum"]["hukum"] in ("iyilesti", "kotulesti", "belirsiz"):
            a["olculen"] += 1
            a[o["olcum"]["hukum"]] += 1
    return k


# ---------- aylık özet ----------

def _ay_araligi(ay):
    y, m = map(int, ay.split("-"))
    bas = date(y, m, 1)
    return bas, (date(y + (m == 12), m % 12 + 1, 1))


def _ay_toplam(defter, bas, bit):
    sonuc = {}
    for s in defter["siparisler"].values():
        t = date.fromisoformat(s["t"])
        if not (bas <= t < bit):
            continue
        k = sonuc.setdefault(s["k"], {"siparis": 0, "iptal": 0, "iade": 0, "adet": 0, "ciro": 0.0, "sku": {}})
        if _iptal(s["d"]):
            k["iptal"] += 1
        elif _iade(s["d"]):
            k["iade"] += 1
        else:
            k["siparis"] += 1
            k["adet"] += sum(x[1] for x in s["s"])
            k["ciro"] += sum(x[2] for x in s["s"])
            for x in s["s"]:
                k["sku"][x[0]] = k["sku"].get(x[0], 0.0) + x[2]
    return sonuc


def aylik_ozet(ay, dizin=None, veri_kok=None):
    """Kodla üretilen aylık özet (markdown). ay: 'YYYY-AA'."""
    from baglayicilar import analiz
    bas, bit = _ay_araligi(ay)
    onceki_bas = date(bas.year - (bas.month == 1), (bas.month - 2) % 12 + 1, 1)
    defter = defter_oku(dizin)
    bu, once = _ay_toplam(defter, bas, bit), _ay_toplam(defter, onceki_bas, bas)
    s = [f"# Aylık özet — {ay}", "", "_Kodla üretildi (model çağrılmadı). Sipariş defterine dayanır; defter kayıt öncesi aylar eksik olabilir._", "",
         "## Kanal bazında satış", "", "| Kanal | Geçerli sipariş | Adet | Ciro (TL) | Önceki aya göre | İptal oranı |", "|---|---|---|---|---|---|"]
    toplam = 0.0
    for kanal in KANALLAR:
        k = bu.get(kanal)
        if not k:
            continue
        toplam += k["ciro"]
        eski = once.get(kanal, {}).get("ciro")
        fark = f"%{(k['ciro'] - eski) / eski * 100:+.0f}" if eski else "—"
        tum = k["siparis"] + k["iptal"] + k["iade"]
        s.append(f"| {kanal} | {k['siparis']} | {k['adet']} | {k['ciro']:,.2f} | {fark} | "
                 f"{('%' + format(k['iptal'] / tum * 100, '.1f')) if tum else '—'} |")
    if not bu:
        s.append("| _bu ayda defterde sipariş yok_ | | | | | |")
    else:
        s += ["", f"**Toplam geçerli ciro: {toplam:,.2f} TL** (para birimi: kanal verisine göre; Ozon/Temu TL olmayabilir, bkz. ilgili özet)"]
        eniyi = sorted(((v, sku) for k in bu.values() for sku, v in k["sku"].items()), reverse=True)[:5]
        if eniyi:
            s += ["", "En çok ciro getiren ürünler (tüm kanallar): " + ", ".join(f"{sku} ({v:,.0f} TL)" for v, sku in eniyi)]
    ozet = _oku_yol(os.path.join(veri_kok or analiz.VERI_KOK, "analiz", "ozet.json")) or {}
    if ozet:
        s += ["", "## Marj durumu (son analiz)", ""]
        for kanal, d in (ozet.get("marj_durumlari") or {}).items():
            s.append(f"- {kanal}: " + ", ".join(f"{a}: {n}" for a, n in sorted(d.items())))
        if ozet.get("eksik_veri") and any(ozet["eksik_veri"].values()):
            s.append("- Eksik veri nedeniyle hesaplanamayanlar var (analiz özetine bak).")
    fin = _oku_yol(os.path.join(veri_kok or analiz.VERI_KOK, "finans", "ozet.json")) or {}
    if fin.get("hakedis_ozeti"):
        s += ["", "## Komisyon ve hakediş (son rapor)", ""]
        for kanal, h in fin["hakedis_ozeti"].items():
            if h.get("efektif_komisyon_orani") is not None:
                s.append(f"- {kanal}: efektif komisyon %{h['efektif_komisyon_orani'] * 100:.1f}, net hakediş {h['net']:,.2f} TL")
    s += ["", "## Reklam geri dönüşü", "", "- Reklam verisi bu sürümde yok (kapsam dışı): ROAS/ACOS raporlanamaz."]
    on = [o for o in liste(dizin) if o["olusturma"][:7] == ay or (o["olcum"] or {}).get("zaman", "")[:7] == ay]
    s += ["", "## Ajan önerileri ve sonuçları", ""]
    if not on:
        s.append("- Bu ay öneri kaydı yok.")
    else:
        k = karne(on)
        s += ["| Ajan | Önerilen | Onaylanan | Reddedilen | Uygulanan | Ölçülen | İyileşti | Kötüleşti | Belirsiz |", "|---|---|---|---|---|---|---|---|---|"]
        for a, v in sorted(k.items()):
            s.append(f"| {a} | {v['onerilen']} | {v['onaylanan']} | {v['reddedilen']} | {v['uygulanan']} | {v['olculen']} | "
                     f"{v['iyilesti']} | {v['kotulesti']} | {v['belirsiz']} |")
        olculen = [o for o in on if o["durum"] == "olculdu" and o["olcum"]["hukum"] in ("iyilesti", "kotulesti")]
        if olculen:
            s += ["", "Ölçülmüş sonuçlar (belirti, nedensellik değil):", ""]
            for o in olculen:
                d = o["olcum"].get("adet_degisim_orani")
                s.append(f"- **{o['olcum']['hukum']}** — «{o['baslik']}» ({o['ajan']}, {o['kanal']}): "
                         + ("sıfırdan satış" if d is None else f"satış hızı %{d * 100:+.0f}"))
        bekl = sum(1 for o in on if o["durum"] == "bekliyor")
        if bekl:
            s += ["", f"- Karar bekleyen: {bekl} öneri."]
    return "\n".join(s) + "\n"


def ozet_satirlari(dizin=None):
    """Günlük özet için kısa durum satırları."""
    o = liste(dizin)
    sayim = {d: sum(1 for x in o if x["durum"] == d) for d in DURUMLAR}
    return sayim


def main():
    ap = argparse.ArgumentParser(description="Karar defteri")
    ap.add_argument("--defter", action="store_true", help="sipariş defterini kanal çıktılarından güncelle")
    ap.add_argument("--olc", action="store_true", help="vadesi gelen 'uygulandı' önerilerini ölç")
    ap.add_argument("--liste", action="store_true")
    ap.add_argument("--aylik", nargs="?", const="", metavar="YYYY-AA")
    a = ap.parse_args()
    if a.defter:
        print("defter:", defter_guncelle())
    if a.olc:
        print("ölçülen:", olcum_calistir() or "vadesi gelen yok")
    if a.liste:
        for o in liste():
            print(f"{o['id']} [{o['durum']}] {o['ajan']}: {o['baslik']}")
    if a.aylik is not None:
        ay = a.aylik or datetime.now().strftime("%Y-%m")
        d = os.path.join(ortak.CIKTI_DIZINI, "aylik")
        os.makedirs(d, exist_ok=True)
        yol = os.path.join(d, f"{ay}.md")
        with open(yol, "w", encoding="utf-8") as f:
            f.write(aylik_ozet(ay))
        print("yazıldı:", os.path.relpath(yol, ortak.KOK))
    if not (a.defter or a.olc or a.liste or a.aylik is not None):
        ap.print_help()


if __name__ == "__main__":
    main()
