#!/usr/bin/env python3
"""Yayın kuyruğu (Faz 15): sosyal medya taslağı -> onay -> (kullanıcı elle paylaşır) -> yayınlandı. Yalnız stdlib, model/ağ YOK.

Akış (sistem HİÇBİR ŞEY yayınlamaz; paylaşan kullanıcıdır):
  1. Ajan çıktısındaki `<gonderiler>[...]</gonderiler>` bloğu kuyruğa `taslak` düşer (ya da panelden elle eklenir).
  2. Kullanıcı metni düzenler, onaylar (`onaylandi`) ya da reddeder.
  3. Onaylanan gönderi "hazır metin" (metin + hashtag) olarak panoya kopyalanır; kullanıcı platformda kendisi paylaşır
     ve "yayınlandı" der (isteğe bağlı https bağlantısıyla). Bağlantı sonradan Meta verisiyle eşleştirmeye yarar.
Dosya (git'e girmez): durum/yayin_kuyrugu.json. Dışarıdan/ajandan gelen metin VERİ'dir: ekranda yalnız metin olarak gösterilir.
"""
import json
import re
import secrets
import sys
import os
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import oneriler  # noqa: E402  (aynı kilit/atomik yazma yardımcıları)

DOSYA = "yayin_kuyrugu.json"
PLATFORMLAR = ("facebook", "instagram", "linkedin", "diger")
DURUMLAR = ("taslak", "onaylandi", "yayinlandi", "reddedildi", "iptal")
GECIS = {"taslak": {"onaylandi", "reddedildi", "iptal"}, "onaylandi": {"yayinlandi", "taslak", "reddedildi", "iptal"},
         "reddedildi": {"taslak"}, "yayinlandi": set(), "iptal": set()}
DUZENLENEBILIR = ("taslak", "onaylandi")
LIMITLER = {"facebook": 5000, "instagram": 2200, "linkedin": 3000, "diger": 5000}   # uyarı eşiği (karakter)
MAKS_METIN, MAKS_NOT, MAKS_ETIKET, MAKS_KOSU = 5000, 500, 30, 10
ID_DESENI = re.compile(r"^g-\d{8}-\d{6}-[0-9a-f]{4}$")
TARIH_DESENI = re.compile(r"^\d{4}-\d{2}-\d{2}( \d{2}:\d{2})?$")
GONDERI_DESENI = re.compile(r"<gonderiler>(.*?)</gonderiler>", re.S)


def _etiketler(x):
    ham = x if isinstance(x, list) else re.split(r"[\s,]+", x) if isinstance(x, str) else []
    sonuc = []
    for e in ham:
        e = re.sub(r"[^\w]", "", str(e).lstrip("#"), flags=re.U)[:40]
        if e and e not in sonuc:
            sonuc.append(e)
    return sonuc[:MAKS_ETIKET]


def _tarih(x):
    x = str(x or "").strip()
    if not TARIH_DESENI.match(x):
        return None
    try:
        datetime.strptime(x, "%Y-%m-%d %H:%M" if " " in x else "%Y-%m-%d")
    except ValueError:
        return None
    return x


def _https(x):
    x = str(x or "").strip()
    return x[:300] if x.lower().startswith("https://") and " " not in x else None


def _normalize(o, ajan, kosu_id, simdi):
    if not isinstance(o, dict) or not str(o.get("metin") or "").strip():
        return None
    platform = o.get("platform") if o.get("platform") in PLATFORMLAR else "diger"
    return {"id": f"g-{simdi:%Y%m%d-%H%M%S}-{secrets.token_hex(2)}", "ajan": ajan, "kosu_id": kosu_id,
            "olusturma": simdi.isoformat(timespec="seconds"), "platform": platform,
            "metin": str(o["metin"]).strip()[:MAKS_METIN], "gorsel_notu": str(o.get("gorsel_notu") or "").strip()[:MAKS_NOT],
            "hashtag": _etiketler(o.get("hashtag")), "planlanan": _tarih(o.get("planlanan")),
            "durum": "taslak", "karar_zamani": None, "yayin_baglantisi": None}


def liste(dizin=None):
    return (oneriler._oku(DOSYA, dizin, {}) or {}).get("gonderiler", [])


def kaydet(ajan, kosu_id, gonderiler, simdi=None, dizin=None):
    """Taslakları kuyruğa ekler (aynı koşu + aynı metin tekrar eklenmez). Eklenen id'leri döner."""
    simdi = simdi or datetime.now()
    yeni = []
    with oneriler._kilitli(dizin):
        veri = oneriler._oku(DOSYA, dizin, {}) or {}
        kayit = veri.setdefault("gonderiler", [])
        var = {(k.get("kosu_id"), k["metin"]) for k in kayit}
        for o in (gonderiler or [])[:MAKS_KOSU]:
            n = _normalize(o, ajan, kosu_id, simdi)
            if n and (kosu_id, n["metin"]) not in var:
                kayit.append(n)
                yeni.append(n["id"])
        veri["surum"] = 1
        oneriler._yaz(DOSYA, veri, dizin)
    return yeni


def cikti_kaydi(ajan, kosu_id, metin, simdi=None, dizin=None):
    """Ajan çıktısından <gonderiler> bloğunu ayırır, kuyruğa yazar. (temiz_metin, [id]) döner. Blok yoksa/bozuksa kuyruğa bir şey eklenmez."""
    m = GONDERI_DESENI.search(metin or "")
    liste_ = []
    if m:
        try:
            ham = json.loads(m.group(1).strip())
            liste_ = ham if isinstance(ham, list) else []
        except ValueError:
            liste_ = []
    temiz = GONDERI_DESENI.sub("", metin or "").strip()
    return temiz, (kaydet(ajan, kosu_id, liste_, simdi, dizin) if liste_ else [])


def ekle(platform, metin, gorsel_notu="", hashtag=None, planlanan=None, simdi=None, dizin=None):
    """Elle taslak ekler. Geçersizse ValueError."""
    o = {"platform": platform, "metin": metin, "gorsel_notu": gorsel_notu, "hashtag": hashtag, "planlanan": planlanan}
    if platform not in PLATFORMLAR:
        raise ValueError("platform: " + " | ".join(PLATFORMLAR))
    if not str(metin or "").strip():
        raise ValueError("metin gerekli")
    ids = kaydet("kullanici", "elle-" + secrets.token_hex(3), [o], simdi, dizin)
    return ids[0]


def _bul(kayit, gid):
    for k in kayit:
        if k["id"] == gid:
            return k
    raise KeyError("gönderi bulunamadı")


def guncelle(gid, alanlar, simdi=None, dizin=None):
    """Taslak/onaylı gönderinin metin, gorsel_notu, hashtag, planlanan, platform alanlarını düzenler. Onaylı gönderi düzenlenirse taslağa döner."""
    with oneriler._kilitli(dizin):
        veri = oneriler._oku(DOSYA, dizin, {}) or {}
        g = _bul(veri.get("gonderiler", []), gid)
        if g["durum"] not in DUZENLENEBILIR:
            raise ValueError(f"{g['durum']} durumundaki gönderi düzenlenemez")
        if "metin" in alanlar:
            if not str(alanlar["metin"] or "").strip():
                raise ValueError("metin boş olamaz")
            g["metin"] = str(alanlar["metin"]).strip()[:MAKS_METIN]
        if "platform" in alanlar:
            if alanlar["platform"] not in PLATFORMLAR:
                raise ValueError("platform: " + " | ".join(PLATFORMLAR))
            g["platform"] = alanlar["platform"]
        if "gorsel_notu" in alanlar:
            g["gorsel_notu"] = str(alanlar["gorsel_notu"] or "").strip()[:MAKS_NOT]
        if "hashtag" in alanlar:
            g["hashtag"] = _etiketler(alanlar["hashtag"])
        if "planlanan" in alanlar:
            g["planlanan"] = _tarih(alanlar["planlanan"])
        if g["durum"] == "onaylandi":
            g["durum"], g["karar_zamani"] = "taslak", None      # değişen metin yeniden onay ister
        oneriler._yaz(DOSYA, veri, dizin)
        return g


def durum_degistir(gid, yeni, baglanti=None, simdi=None, dizin=None):
    if yeni not in DURUMLAR:
        raise ValueError("durum: " + " | ".join(DURUMLAR))
    simdi = simdi or datetime.now()
    with oneriler._kilitli(dizin):
        veri = oneriler._oku(DOSYA, dizin, {}) or {}
        g = _bul(veri.get("gonderiler", []), gid)
        if yeni not in GECIS[g["durum"]]:
            raise ValueError(f"{g['durum']} durumundan {yeni} durumuna geçilemez")
        g["durum"], g["karar_zamani"] = yeni, simdi.isoformat(timespec="seconds")
        if yeni == "yayinlandi":
            if baglanti and not _https(baglanti):
                raise ValueError("bağlantı https:// ile başlamalı")
            g["yayin_baglantisi"] = _https(baglanti)
        oneriler._yaz(DOSYA, veri, dizin)
        return g


def hazir_metin(g):
    """Panoya kopyalanacak metin: gönderi + hashtag'ler."""
    etiket = " ".join("#" + e for e in g.get("hashtag") or [])
    return g["metin"] + (("\n\n" + etiket) if etiket else "")


def uyarilar(g):
    u = []
    n = len(hazir_metin(g))
    if n > LIMITLER.get(g["platform"], 5000):
        u.append(f"{g['platform']} için çok uzun ({n} karakter)")
    if g["platform"] == "instagram" and len(g.get("hashtag") or []) > 30:
        u.append("Instagram en çok 30 hashtag kabul eder")
    if g["platform"] == "instagram" and not g.get("gorsel_notu"):
        u.append("Instagram gönderisi görsel ister: görsel notu boş")
    return u


# ---------- performans geri bildirimi ----------

OLCUM_BEKLEME_GUN = 3          # yayından sonra etkileşimin oturması için
YAKIN, ZAYIF_ESIK, IYI_ESIK, MIN_TABAN = 150, 0.75, 1.25, 5


def _norm(m):
    return " ".join(str(m or "").lower().split())


def _meta_oku(veri_kok, platform):
    for yol in (os.path.join(veri_kok, "meta", f"{platform}.json"), os.path.join(veri_kok, "meta", "ozet.json")):
        try:
            with open(yol, encoding="utf-8") as f:
                yield json.load(f)
        except (OSError, ValueError):
            yield None


def performans_olc(simdi=None, dizin=None, veri_kok=None, hafizaya=True):
    """Yayınlanmış gönderileri Meta çekimindeki gönderilerle (metin başı + tarih) eşler; hesap ortalamasıyla kıyaslar,
    ajan hafızasına bir satır yazar. Belirti verir, nedensellik iddia etmez. Ölçülen id'leri döner."""
    simdi = simdi or datetime.now()
    veri_kok = veri_kok or os.path.join(oneriler.ortak.KOK, "veri")
    olculen = []
    with oneriler._kilitli(dizin):
        veri = oneriler._oku(DOSYA, dizin, {}) or {}
        for g in veri.get("gonderiler", []):
            if g["durum"] != "yayinlandi" or g.get("performans") or g["platform"] not in ("facebook", "instagram"):
                continue
            try:
                yayin = datetime.fromisoformat(g["karar_zamani"])
            except (TypeError, ValueError):
                continue
            if (simdi - yayin) < timedelta(days=OLCUM_BEKLEME_GUN):
                continue
            hesap, ozet = _meta_oku(veri_kok, g["platform"])
            if not isinstance(hesap, dict) or not isinstance(ozet, dict):
                continue
            anahtar = _norm(g["metin"])[:YAKIN]          # gönderide hashtag eklenmiş olabilir: metin başıyla eşle (çekimde metin 200 karaktere kısalır)
            post = next((p for p in hesap.get("gonderiler", []) if anahtar and _norm(p.get("metin")).startswith(anahtar)
                         and str(p.get("tarih", ""))[:10] >= g["olusturma"][:10]), None)
            if not post:
                continue
            taban = (ozet.get(g["platform"]) or {})
            ort, n = taban.get("ortalama_etkilesim"), taban.get("gonderi_sayisi") or 0
            oran = round(post["etkilesim"] / ort, 2) if ort else None
            hukum = "belirsiz" if oran is None or n < MIN_TABAN else ("iyi" if oran >= IYI_ESIK else "zayif" if oran <= ZAYIF_ESIK else "ortalama")
            g["performans"] = {"zaman": simdi.isoformat(timespec="seconds"), "etkilesim": post["etkilesim"], "tepki": post.get("tepki"), "yorum": post.get("yorum"),
                               "paylasim": post.get("paylasim"), "hesap_ortalamasi": ort, "oran": oran, "hukum": hukum,
                               "not": "Belirti, nedensellik değil: saat, görsel ve gündem etkisi kontrol edilmedi."}
            olculen.append(g["id"])
            if hafizaya and hukum != "belirsiz" and g["ajan"] != "kullanici":
                oneriler.hafizaya_yaz(g["ajan"], f"Yayın sonucu [{g['id']}]: {g['platform']} gönderisi «{g['metin'][:60]}» hesap ortalamasının {oran} katı etkileşim aldı → {hukum}. "
                                                 "(Belirti, nedensellik değil.) Benzer içerik yazarken bunu hesaba kat.", simdi)
        if olculen:
            oneriler._yaz(DOSYA, veri, dizin)
    return olculen


def yanit(dizin=None):
    l = liste(dizin)
    sayim = {d: sum(1 for x in l if x["durum"] == d) for d in DURUMLAR}
    ciktilar = [{**g, "hazir_metin": hazir_metin(g), "uyarilar": uyarilar(g)} for g in sorted(l, key=lambda x: x["olusturma"], reverse=True)]
    return {"gonderiler": ciktilar, "sayim": sayim}


if __name__ == "__main__":
    y = yanit()
    print(json.dumps(y["sayim"], ensure_ascii=False))
