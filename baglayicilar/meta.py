#!/usr/bin/env python3
"""Meta (Facebook Sayfası + Instagram işletme hesabı) salt-okuma bağlayıcısı (yalnız stdlib).

python baglayicilar/meta.py                 # son 90 gün: gönderiler, etkileşim, takipçi
python baglayicilar/meta.py --gun 30
python baglayicilar/meta.py --sadece facebook   # facebook | instagram | hepsi(varsayılan)
python baglayicilar/meta.py --sema          # her uçtan 1 kayıt: yalnız ALAN ADLARI ve tipler (değer yok)

Doğrulama durumu (DİKKAT): Graph API uçları ve alan adları (/{sayfa}/published_posts, /{ig}/media, reactions/comments
summary, followers_count) Meta'nın bilinen sözleşmesinden yazıldı; gerçek hesapla denenmedi. `--sema` ilk testtir.
Yetkiler: Facebook için `pages_read_engagement` (+ `pages_show_list`), Instagram için `instagram_basic`. Yazma yetkisi
(`pages_manage_posts`, `instagram_content_publish`) İSTENMEZ ve kullanılmaz. Sayfa erişim anahtarı (Page Access Token) kullan;
kullanıcı anahtarı kısa ömürlüdür. Uzun ömürlü anahtar için Meta geliştirici panelinden takas edilir (kod bunu yapmaz).

Kimlik: `.env`: META_SAYFA_ID, META_SAYFA_ANAHTARI, META_INSTAGRAM_ID (isteğe bağlı). Anahtar `Authorization: Bearer`
başlığıyla gider (adrese yazılmaz, hata mesajlarına girmez).

Güvenlik: yalnız GET; yorum METİNLERİ ve kişi adları çekilmez/saklanmaz (yalnız sayılar). Gönderi metni 200 karaktere kısaltılır.
Sayfalama `paging.next` adresini izlemez (içinde anahtar olabilir); yalnız `after` imleci kullanılır.

Çıktı (`veri/meta/`, git'e girmez): gonderiler.json, ozet.json (şema satış kanallarından FARKLIDIR: sosyal etkileşim özeti).
"""
import argparse
import os
import sys
import time
from datetime import datetime, timezone

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from baglayicilar import temel  # noqa: E402
from baglayicilar.temel import BaglayiciHatasi, sayi  # noqa: E402
import ortak  # noqa: E402

HOST = "graph.facebook.com"
SURUM = "v21.0"
TABAN = f"https://{HOST}/{SURUM}"
SAYFA_BOYUT = 50
MAKS_SAYFA = 6
VARSAYILAN_GUN = 90
SESSIZLIK_GUN = 7
CIKTI_DIZINI = os.path.join(ortak.VERI_DIZINI, "meta")
FB_ALANLAR = ("id,created_time,message,permalink_url,shares,status_type,"
              "reactions.summary(total_count).limit(0),comments.summary(total_count).limit(0)")
IG_ALANLAR = "id,caption,media_type,timestamp,permalink,like_count,comments_count"
GUNLER = ("Pazartesi", "Salı", "Çarşamba", "Perşembe", "Cuma", "Cumartesi", "Pazar")
DESTEKLENMEYEN = {"yorum_metni": "Yorum metinleri ve kişi adları bilerek çekilmez.",
                  "yazma": "Paylaşım/silme/yorum yanıtlama yok: bağlayıcı yalnız okur."}


def kimlik_oku():
    sayfa = os.environ.get("META_SAYFA_ID", "").strip()
    anahtar = os.environ.get("META_SAYFA_ANAHTARI", "").strip()
    ig = os.environ.get("META_INSTAGRAM_ID", "").strip()
    eksik = [a for a, d in (("META_SAYFA_ID", sayfa), ("META_SAYFA_ANAHTARI", anahtar)) if not d]
    if eksik:
        raise BaglayiciHatasi("eksik ortam değişkeni (.env): " + ", ".join(eksik))
    return sayfa, anahtar, ig


class Istemci(temel.HttpIstemci):
    def __init__(self, sayfa_id, anahtar, ig_id="", http_al=None, uyku=time.sleep):
        super().__init__({HOST}, {"Authorization": f"Bearer {anahtar}", "Accept": "application/json"}, http_al, uyku)
        self.sayfa_id, self.ig_id = sayfa_id, ig_id

    def graf(self, yol, sorgu, etiket):
        try:
            yanit = self.al_url(f"{TABAN}/{yol}", sorgu, etiket)
        except BaglayiciHatasi as e:
            # Graph API geçersiz anahtar/izin/ID için 401/403 yerine çoğunlukla HTTP 400 döner
            if "HTTP 400" in str(e):
                raise BaglayiciHatasi(f"{etiket}: kimlik reddedildi ya da ID/izin hatalı (HTTP 400); sayfa/hesap ID'sini, "
                                      "anahtarın süresini ve izinleri (pages_read_engagement / instagram_basic / ads_read) kontrol et") from e
            raise
        if not isinstance(yanit, dict):
            raise BaglayiciHatasi(f"{etiket}: beklenmeyen yanıt")
        return yanit


def _zaman(s):
    try:
        return datetime.strptime(str(s), "%Y-%m-%dT%H:%M:%S%z")
    except ValueError:
        return None


def _toplam(x):
    return int(sayi(((x or {}).get("summary") or {}).get("total_count"))) if isinstance(x, dict) else 0


def _kisalt(s, n=200):
    return " ".join(str(s or "").split())[:n]


# ---------- sadeleştirme (yalnız beyaz liste) ----------

def fb_sade(g):
    tepki, yorum = _toplam(g.get("reactions")), _toplam(g.get("comments"))
    paylasim = int(sayi((g.get("shares") or {}).get("count"))) if isinstance(g.get("shares"), dict) else 0
    return {"platform": "facebook", "id": g.get("id"), "tarih": g.get("created_time"), "tur": g.get("status_type") or "post",
            "metin": _kisalt(g.get("message")), "baglanti": g.get("permalink_url"),
            "tepki": tepki, "yorum": yorum, "paylasim": paylasim, "etkilesim": tepki + yorum + paylasim}


def ig_sade(g):
    tepki, yorum = int(sayi(g.get("like_count"))), int(sayi(g.get("comments_count")))
    return {"platform": "instagram", "id": g.get("id"), "tarih": g.get("timestamp"), "tur": (g.get("media_type") or "").lower() or "media",
            "metin": _kisalt(g.get("caption")), "baglanti": g.get("permalink"),
            "tepki": tepki, "yorum": yorum, "paylasim": 0, "etkilesim": tepki + yorum}


# ---------- çekim ----------

def _sayfala(ist, yol, alanlar, sade, gun, simdi, etiket):
    sonuc, imlec, goruldu = [], None, set()
    for _ in range(MAKS_SAYFA):
        sorgu = {"fields": alanlar, "limit": SAYFA_BOYUT}
        if imlec:
            sorgu["after"] = imlec
        yanit = ist.graf(yol, sorgu, etiket)
        parca = [g for g in (yanit.get("data") or []) if isinstance(g, dict)]
        eski = False
        for g in parca:
            k = sade(g)
            t = _zaman(k["tarih"])
            if k["id"] in goruldu:
                continue
            goruldu.add(k["id"])
            if t and (simdi - t).days > gun:
                eski = True            # gönderiler yeniden eskiye sıralı: pencere dışına çıkıldı
                continue
            sonuc.append(k)
        imlec = (((yanit.get("paging") or {}).get("cursors") or {}).get("after"))
        if not parca or eski or not imlec or not (yanit.get("paging") or {}).get("next"):
            break
    return sonuc


def facebook_cek(ist, gun, simdi=None):
    simdi = simdi or datetime.now(timezone.utc)
    profil = ist.graf(ist.sayfa_id, {"fields": "name,followers_count,fan_count"}, "facebook_profil")
    gonderiler = _sayfala(ist, f"{ist.sayfa_id}/published_posts", FB_ALANLAR, fb_sade, gun, simdi, "facebook_gonderi")
    return {"profil": {"ad": profil.get("name"), "takipci": int(sayi(profil.get("followers_count") or profil.get("fan_count")))},
            "gonderiler": gonderiler}


def instagram_cek(ist, gun, simdi=None):
    simdi = simdi or datetime.now(timezone.utc)
    profil = ist.graf(ist.ig_id, {"fields": "username,followers_count,media_count"}, "instagram_profil")
    gonderiler = _sayfala(ist, f"{ist.ig_id}/media", IG_ALANLAR, ig_sade, gun, simdi, "instagram_gonderi")
    return {"profil": {"ad": profil.get("username"), "takipci": int(sayi(profil.get("followers_count")))},
            "gonderiler": gonderiler}


# ---------- özet ----------

def platform_ozeti(veri, gun, simdi):
    g, profil = veri["gonderiler"], veri["profil"]
    n = len(g)
    ort = round(sum(x["etkilesim"] for x in g) / n, 1) if n else None
    takipci = profil.get("takipci") or 0

    def grup(anahtar):
        t = {}
        for x in g:
            t.setdefault(anahtar(x), []).append(x["etkilesim"])
        return {k: {"gonderi": len(v), "ortalama_etkilesim": round(sum(v) / len(v), 1)} for k, v in sorted(t.items(), key=lambda i: str(i[0]))}

    def gun_adi(x):
        t = _zaman(x["tarih"])
        return GUNLER[t.astimezone(temel.TR).weekday()] if t else "?"

    kisa = lambda x: {k: x[k] for k in ("id", "tarih", "tur", "metin", "baglanti", "etkilesim", "tepki", "yorum", "paylasim")}  # noqa: E731
    sirali = sorted(g, key=lambda x: x["etkilesim"], reverse=True)
    sonlar = [t for t in (_zaman(x["tarih"]) for x in g) if t]
    son_yas = (simdi - max(sonlar)).days if sonlar else None
    return {"hesap": profil.get("ad"), "takipci": takipci, "gonderi_sayisi": n,
            "haftalik_gonderi": round(n / (gun / 7), 2), "ortalama_etkilesim": ort,
            "etkilesim_orani": round(ort / takipci, 4) if ort is not None and takipci else None,
            "son_gonderi_yas_gun": son_yas, "sessiz": son_yas is None or son_yas > SESSIZLIK_GUN,
            "tur_ortalama": grup(lambda x: x["tur"]), "gun_ortalama": grup(gun_adi),
            "en_iyi": [kisa(x) for x in sirali[:5]], "en_zayif": [kisa(x) for x in sirali[-3:]] if n > 5 else []}


def ozet_uret(veriler, gun=VARSAYILAN_GUN, simdi=None):
    simdi = simdi or datetime.now(timezone.utc)
    o = {"olusturma": simdi.astimezone(temel.TR).isoformat(timespec="seconds"), "pencere_gun": gun,
         "not": "Etkileşim = tepki + yorum + paylaşım (Instagram'da tepki + yorum). Sayılar nedensellik göstermez, belirtidir."}
    for ad, v in veriler.items():
        o[ad] = platform_ozeti(v, gun, simdi)
    return o


def calistir(ist, gun=VARSAYILAN_GUN, sadece="hepsi", dizin=None):
    kaynaklar = {}
    if sadece in ("hepsi", "facebook"):
        kaynaklar["facebook"] = ("facebook.json", lambda: facebook_cek(ist, gun))
    if sadece in ("hepsi", "instagram") and ist.ig_id:
        kaynaklar["instagram"] = ("instagram.json", lambda: instagram_cek(ist, gun))
    if not kaynaklar:
        raise BaglayiciHatasi("çekilecek hesap yok (Instagram için META_INSTAGRAM_ID gerekir)")
    return temel.calistir_kaynaklar(
        kaynaklar, "hepsi", dizin or CIKTI_DIZINI, {},
        lambda v, k: ozet_uret(v, gun), desteklenmeyen=DESTEKLENMEYEN)


def sema_goster(ist):
    sorgular = {
        "facebook_profil": (lambda: ist.graf(ist.sayfa_id, {"fields": "name,followers_count,fan_count"}, "facebook_profil"), lambda v: [v]),
        "facebook_gonderi": (lambda: ist.graf(f"{ist.sayfa_id}/published_posts", {"fields": FB_ALANLAR, "limit": 1}, "facebook_gonderi"),
                             lambda v: v.get("data") or []),
    }
    if ist.ig_id:
        sorgular["instagram_gonderi"] = (lambda: ist.graf(f"{ist.ig_id}/media", {"fields": IG_ALANLAR, "limit": 1}, "instagram_gonderi"),
                                         lambda v: v.get("data") or [])
    temel.sema_yaz(sorgular)


def main():
    ap = argparse.ArgumentParser(description="Meta (Facebook/Instagram) salt-okuma çekimi")
    ap.add_argument("--gun", type=int, default=VARSAYILAN_GUN, help="kaç gün geriye")
    ap.add_argument("--sadece", choices=("hepsi", "facebook", "instagram"), default="hepsi")
    ap.add_argument("--sema", action="store_true", help="yalnız alan adları/tipler (değer yok)")
    a = ap.parse_args()
    try:
        ist = Istemci(*kimlik_oku())
        if a.sema:
            return sema_goster(ist)
        yazilan, hatalar = calistir(ist, a.gun, a.sadece)
    except BaglayiciHatasi as e:
        raise SystemExit(f"Meta: {e}")
    for y in yazilan:
        print("yazıldı:", os.path.relpath(y, ortak.KOK))
    for k, h in hatalar.items():
        print(f"UYARI {k}: {h}", file=sys.stderr)


if __name__ == "__main__":
    main()
