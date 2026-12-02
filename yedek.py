#!/usr/bin/env python3
"""Gerçek verinin yedeği: git'e GİRMEYEN, yalnız bu bilgisayarda duran dosyaları zip'e alır ve geri yükler. Yalnız stdlib, ağ yok.

python yedek.py                    # yedekler/ofis-yedek-<tarih>.zip oluştur (son 10 yedek tutulur)
python yedek.py --liste            # yedekleri listele
python yedek.py --geri yedekler/ofis-yedek-....zip            # NE DEĞİŞECEĞİNİ göster (hiçbir şey yazmaz)
python yedek.py --geri yedekler/ofis-yedek-....zip --onayla   # geri yükle (ezilecek dosyalar önce yedekler/geri-yukleme-<tarih>/ altına kopyalanır)

Neden: maliyetler, stok, marj/teklif politikası, karar defteri, sipariş defteri, ajan hafızası ve panel raporları `.gitignore`'dadır; disk bozulursa ya da yanlış
silinirse git onları geri getirmez. Bu yedek onları korur.

Dahil: veri/urunler.local.csv, veri/analiz.json, veri/teklif.json, veri/merchant.json, zamanlama.json, ajanlar.json, kopru.json, veri/ithal/ (indirdiğin raporlar),
hafiza/*.md, durum/*.json (karar defteri, sipariş defteri, teklifler, sayaçlar), cikti/teklifler/ (müşteri teklifleri).
DAHİL DEĞİL: `.env` (API anahtarları, parolalar): sırlar yedek zip'ine konmaz; onları parola yöneticisinde sakla. Yeniden üretilebilen veriler (pazaryeri çekimleri,
analiz/denetim çıktıları) de yoktur.
Güvenlik: geri yüklemede her dosyanın SHA-256'sı manifestle doğrulanır, yalnız izinli yollar yazılır ('../' ve mutlak yollar reddedilir: zip-slip).
"""
import argparse
import hashlib
import json
import os
import re
import sys
import zipfile
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ortak  # noqa: E402

KOK = ortak.DATA_KOK        # kalıcı veri kökü (Docker: /app/data); yerelde repo köküyle aynıdır
YEDEK_DIZINI = "yedekler"
DESEN = re.compile(r"^ofis-yedek-\d{8}-\d{6}\.zip$")
DAHIL_DOSYA = ("veri/urunler.local.csv", "veri/analiz.json", "veri/teklif.json", "veri/merchant.json", "zamanlama.json", "ajanlar.json", "kopru.json")
DAHIL_DIZIN = {"veri/ithal": None, "hafiza": (".md",), "durum": (".json",), "cikti/teklifler": None}
HARIC_AD = re.compile(r"(^|/)(\.env[^/]*|[^/]*\.lock|[^/]*\.tmp|__pycache__)(/|$)")
MAKS_DOSYA = 50 * 1024 * 1024
MAKS_TOPLAM = 500 * 1024 * 1024


class YedekHatasi(Exception):
    pass


def _norm(yol):
    return yol.replace("\\", "/").lstrip("./")


def izinli_yol(yol):
    """Yedeğe girebilecek/geri yüklenebilecek göreli yol mu? ('../', mutlak yol, sır dosyası ve izinsiz konumlar reddedilir)."""
    y = yol.replace("\\", "/")
    if not y or y.startswith("/") or re.match(r"^[A-Za-z]:", y) or ".." in y.split("/") or HARIC_AD.search(y):
        return False
    if y in DAHIL_DOSYA:
        return True
    for d, uz in DAHIL_DIZIN.items():
        if y.startswith(d + "/") and (uz is None or y.endswith(uz)):
            return True
    return False


def yedeklenecekler(kok=None):
    kok = kok or KOK
    liste = []
    for g in DAHIL_DOSYA:
        if os.path.isfile(os.path.join(kok, g)):
            liste.append(g)
    for d, uz in DAHIL_DIZIN.items():
        taban = os.path.join(kok, *d.split("/"))
        for yol, _, dosyalar in os.walk(taban):
            for ad in dosyalar:
                g = _norm(os.path.relpath(os.path.join(yol, ad), kok))
                if izinli_yol(g) and not os.path.islink(os.path.join(kok, g)):
                    liste.append(g)
    return sorted(set(liste))


def _sha(yol):
    h = hashlib.sha256()
    with open(yol, "rb") as f:
        for parca in iter(lambda: f.read(1 << 20), b""):
            h.update(parca)
    return h.hexdigest()


def olustur(kok=None, hedef_dizin=None, simdi=None, sakla=10):
    """Yedek zip'i oluşturur; yazılacak dosya yoksa None. Döner: zip yolu."""
    kok = kok or KOK
    simdi = simdi or datetime.now()
    dizin = hedef_dizin or os.path.join(kok, YEDEK_DIZINI)
    dosyalar = yedeklenecekler(kok)
    if not dosyalar:
        return None
    boyutlar = {g: os.path.getsize(os.path.join(kok, g)) for g in dosyalar}
    if any(b > MAKS_DOSYA for b in boyutlar.values()) or sum(boyutlar.values()) > MAKS_TOPLAM:
        raise YedekHatasi("yedeklenecek dosyalar çok büyük (tek dosya ≤ 50 MB, toplam ≤ 500 MB)")
    os.makedirs(dizin, exist_ok=True)
    zip_yolu = os.path.join(dizin, f"ofis-yedek-{simdi:%Y%m%d-%H%M%S}.zip")
    manifest = {"olusturma": simdi.isoformat(timespec="seconds"), "uyari": ".env (sırlar) yedeğe dahil değildir: parola yöneticisinde saklayın.",
                "dosyalar": [{"yol": g, "boyut": boyutlar[g], "sha256": _sha(os.path.join(kok, g))} for g in dosyalar]}
    gecici = zip_yolu + ".tmp"
    with zipfile.ZipFile(gecici, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("manifest.json", json.dumps(manifest, ensure_ascii=False, indent=1))
        for g in dosyalar:
            z.write(os.path.join(kok, g), g)
    os.replace(gecici, zip_yolu)
    eskiler = sorted(f for f in os.listdir(dizin) if DESEN.match(f))
    for f in eskiler[:-sakla] if sakla > 0 else []:      # yalnız kendi desenimizle eşleşen eski yedekler
        os.remove(os.path.join(dizin, f))
    return zip_yolu


def listele(kok=None, hedef_dizin=None):
    dizin = hedef_dizin or os.path.join(kok or KOK, YEDEK_DIZINI)
    if not os.path.isdir(dizin):
        return []
    sonuc = []
    for f in sorted(os.listdir(dizin)):
        if DESEN.match(f):
            yol = os.path.join(dizin, f)
            t = datetime.strptime(f[len("ofis-yedek-"):-4], "%Y%m%d-%H%M%S")
            sonuc.append({"dosya": f, "yol": yol, "zaman": t.isoformat(timespec="seconds"), "boyut": os.path.getsize(yol)})
    return sonuc


def son_yedek(kok=None, hedef_dizin=None, simdi=None):
    """Panel için: {'var': bool, 'yas_saat': float|None, 'dosya': ad}."""
    l = listele(kok, hedef_dizin)
    if not l:
        return {"var": False, "yas_saat": None, "dosya": None}
    son = l[-1]
    yas = max(((simdi or datetime.now()) - datetime.fromisoformat(son["zaman"])).total_seconds() / 3600, 0.0)
    return {"var": True, "yas_saat": round(yas, 1), "dosya": son["dosya"], "adet": len(l)}


def gunluk_gerekirse(kok=None, simdi=None, saat=24):
    """Son yedek `saat`ten eskiyse (ya da hiç yoksa) yeni yedek alır; zamanlayıcıdan BAĞIMSIZDIR (canlıda zamanlama.json yoktur).
    Döner: oluşan zip yolu ya da None (yedek taze / yedeklenecek dosya yok)."""
    s = son_yedek(kok, simdi=simdi)
    if s["var"] and s["yas_saat"] is not None and s["yas_saat"] < saat:
        return None
    return olustur(kok, simdi=simdi)


def _manifest_oku(z):
    try:
        m = json.loads(z.read("manifest.json").decode("utf-8"))
        assert isinstance(m.get("dosyalar"), list)
        return m
    except (KeyError, ValueError, AssertionError) as e:
        raise YedekHatasi("manifest.json yok ya da bozuk: bu bir Ajan Ofisi yedeği değil") from e


def geri_yukle(zip_yolu, kok=None, onayla=False, simdi=None):
    """Plan çıkarır (onayla=False) ya da uygular. Plan: {'yeni': [...], 'degisecek': [...], 'ayni': [...]}. Hash/yol doğrulaması her zaman yapılır."""
    kok = kok or KOK
    simdi = simdi or datetime.now()
    plan = {"yeni": [], "degisecek": [], "ayni": []}
    try:
        z = zipfile.ZipFile(zip_yolu)
    except (OSError, zipfile.BadZipFile) as e:
        raise YedekHatasi(f"yedek açılamadı: {e}") from e
    with z:
        m = _manifest_oku(z)
        icerik = {}
        for d in m["dosyalar"]:
            yol = d.get("yol", "")
            if not izinli_yol(yol):
                raise YedekHatasi(f"izinsiz yol reddedildi: {str(yol)[:80]}")
            try:
                ham = z.read(yol)
            except KeyError as e:
                raise YedekHatasi(f"zip içinde yok: {yol}") from e
            if hashlib.sha256(ham).hexdigest() != d.get("sha256"):
                raise YedekHatasi(f"özet uyuşmuyor (dosya bozulmuş/değiştirilmiş): {yol}")
            icerik[yol] = ham
        for yol, ham in icerik.items():
            hedef = os.path.join(kok, *yol.split("/"))
            if not os.path.isfile(hedef):
                plan["yeni"].append(yol)
            elif _sha(hedef) != hashlib.sha256(ham).hexdigest():
                plan["degisecek"].append(yol)
            else:
                plan["ayni"].append(yol)
        if not onayla:
            return plan
        koruma = os.path.join(kok, YEDEK_DIZINI, f"geri-yukleme-{simdi:%Y%m%d-%H%M%S}")
        for yol in plan["degisecek"]:
            kopya = os.path.join(koruma, *yol.split("/"))
            os.makedirs(os.path.dirname(kopya), exist_ok=True)
            with open(os.path.join(kok, *yol.split("/")), "rb") as src, open(kopya, "wb") as dst:
                dst.write(src.read())
        for yol in plan["yeni"] + plan["degisecek"]:
            hedef = os.path.join(kok, *yol.split("/"))
            os.makedirs(os.path.dirname(hedef), exist_ok=True)
            gecici = hedef + ".tmp"
            with open(gecici, "wb") as f:
                f.write(icerik[yol])
            os.replace(gecici, hedef)
    plan["ezilen_dosyalarin_kopyasi"] = os.path.relpath(koruma, kok) if plan["degisecek"] else None
    return plan


def main():
    ap = argparse.ArgumentParser(description="Gerçek verinin yedeği / geri yükleme")
    ap.add_argument("--liste", action="store_true")
    ap.add_argument("--geri", metavar="ZIP")
    ap.add_argument("--onayla", action="store_true", help="geri yüklemeyi gerçekten uygula (yoksa yalnız plan)")
    ap.add_argument("--sakla", type=int, default=10, help="tutulacak yedek sayısı (varsayılan 10)")
    a = ap.parse_args()
    try:
        if a.liste:
            for y in listele():
                print(f"{y['dosya']}  {y['boyut'] / 1024:.0f} KB")
            return
        if a.geri:
            p = geri_yukle(a.geri, onayla=a.onayla)
            print(f"yeni: {len(p['yeni'])} · değişecek: {len(p['degisecek'])} · aynı: {len(p['ayni'])}")
            for y in p["degisecek"]:
                print("  değişecek:", y)
            if not a.onayla:
                print("Hiçbir şey yazılmadı. Uygulamak için --onayla ekleyin (ezilen dosyalar önce yedekler/geri-yukleme-*/ altına kopyalanır).")
            elif p.get("ezilen_dosyalarin_kopyasi"):
                print("ezilen dosyaların kopyası:", p["ezilen_dosyalarin_kopyasi"])
            return
        yol = olustur(sakla=a.sakla)
        print("yedeklenecek dosya yok" if yol is None else f"yedek: {os.path.relpath(yol, KOK)} ({os.path.getsize(yol) / 1024:.0f} KB)")
        print("Not: .env (API anahtarları) yedeğe girmez; parola yöneticisinde saklayın.")
    except YedekHatasi as e:
        raise SystemExit(f"Yedek: {e}")


if __name__ == "__main__":
    main()
