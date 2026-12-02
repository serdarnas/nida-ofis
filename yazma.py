#!/usr/bin/env python3
"""Yazma yetkisi (Faz 16): onaylı gönderiyi kullanıcının tek tıklamasıyla Facebook Sayfasında yayınlar. Yalnız stdlib.

Bu modül SİSTEMİN TEK "yazan" yeridir ve bilerek dardır:
- Varsayılan KAPALI: `.env`'de ayrı bir yazma anahtarı (`META_YAZMA_ANAHTARI`, `pages_manage_posts`) yoksa hiçbir şey yazılmaz.
  Okuma anahtarı (`META_SAYFA_ANAHTARI`) yazmak için kullanılmaz.
- Yalnızca `/api/kuyruk/yayinla` ucundan, kullanıcının panelde yaptığı İKİ ADIMLI onayla çağrılır: 1) önizleme (metin + tek
  kullanımlık, 10 dk geçerli, metne bağlı jeton), 2) jetonla yayın. Ajanlar, zamanlayıcı ve kosucu bu modülü İÇE AKTARMAZ (test eder).
- Yalnız durumu `onaylandi` olan, platformu `facebook` olan gönderi; yalnız metin (görsel/video yok); zamanlama yok (hemen yayın).
- Günde en çok `GUNLUK_SINIR` yayın; sunucu ağa açıksa yazma kapalı.
- Ağ hatası/zaman aşımı gibi BELİRSİZ sonuçta otomatik yeniden deneme YOK (çift paylaşım riski): gönderi "belirsiz" işaretlenir,
  kullanıcı sayfayı kontrol edip elle "yayınlandı" ya da "reddet" der.
- Her deneme `durum/yazma_gunlugu.jsonl`'e yazılır (anahtar/jeton YOK; gönderi id, sayfa, metin özeti, sonuç).
"""
import hashlib
import hmac
import json
import os
import secrets
import socket
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import kuyruk  # noqa: E402
import oneriler  # noqa: E402
import ortak  # noqa: E402

HOST = "graph.facebook.com"
SURUM = "v21.0"
GUNLUK_SINIR = 5
JETON_OMRU_SN = 600
ZAMAN_ASIMI = 20
GUNLUK = "yazma_gunlugu.jsonl"
_GIZLI = secrets.token_bytes(32)      # süreç başına rastgele: sunucu yeniden başlarsa jetonlar geçersiz olur
_ISLEMDE = set()


class YazmaHatasi(Exception):
    pass


def _dizin(dizin):
    return dizin or ortak.DURUM_DIZINI


def durum(ortam=None, dizin=None, simdi=None, loopback=True):
    ortam = os.environ if ortam is None else ortam
    anahtar = bool(str(ortam.get("META_YAZMA_ANAHTARI", "")).strip()) and bool(str(ortam.get("META_SAYFA_ID", "")).strip())
    return {"acik": anahtar and loopback, "anahtar_var": anahtar, "ag_acik": not loopback, "gunluk_sinir": GUNLUK_SINIR,
            "bugun_yayin": _bugun_sayisi(dizin, simdi), "kapsam": "Yalnız Facebook Sayfası, yalnız metin, hemen yayın."}


def _gunluk_yaz(kayit, dizin=None, simdi=None):
    d = _dizin(dizin)
    os.makedirs(d, exist_ok=True)
    satir = json.dumps({"zaman": (simdi or datetime.now()).isoformat(timespec="seconds"), **kayit}, ensure_ascii=False)
    with open(os.path.join(d, GUNLUK), "a", encoding="utf-8") as f:
        f.write(satir + "\n")


def gunluk_oku(dizin=None):
    try:
        with open(os.path.join(_dizin(dizin), GUNLUK), encoding="utf-8") as f:
            return [json.loads(s) for s in f if s.strip()]
    except (OSError, ValueError):
        return []


def _bugun_sayisi(dizin, simdi):
    bugun = (simdi or datetime.now()).strftime("%Y-%m-%d")
    return sum(1 for k in gunluk_oku(dizin) if k.get("sonuc") == "tamam" and str(k.get("zaman", "")).startswith(bugun))


def _ozet(metin):
    return hashlib.sha256(metin.encode("utf-8")).hexdigest()[:16]


def _imza(gid, metin, bitis):
    return hmac.new(_GIZLI, f"{gid}|{_ozet(metin)}|{bitis}".encode("utf-8"), hashlib.sha256).hexdigest()


def _gonderi(gid, dizin):
    for g in kuyruk.liste(dizin):
        if g["id"] == gid:
            return g
    raise KeyError("gönderi bulunamadı")


def _kontrol(g, ortam, dizin, simdi, loopback):
    d = durum(ortam, dizin, simdi, loopback)
    if not loopback:
        raise YazmaHatasi("Sunucu ağa açık: yazma yalnız bu bilgisayardan (127.0.0.1) yapılabilir.")
    if not d["anahtar_var"]:
        raise YazmaHatasi("Yazma kapalı: Bağlantılar'da Facebook/Instagram kartına 'Yayın yetkili anahtar' girin (pages_manage_posts).")
    if g["platform"] != "facebook":
        raise YazmaHatasi("Yalnız Facebook gönderileri buradan yayınlanır; diğerlerini elle paylaşın.")
    if g["durum"] != "onaylandi":
        raise YazmaHatasi("Yalnız onaylı gönderi yayınlanır.")
    if g.get("yayin_denemesi") == "belirsiz":
        raise YazmaHatasi("Önceki deneme belirsiz bitti: Facebook sayfanızı kontrol edin; yayınlandıysa 'Yayınlandı', değilse 'Reddet' deyin.")
    if d["bugun_yayin"] >= GUNLUK_SINIR:
        raise YazmaHatasi(f"Günlük yayın sınırına ({GUNLUK_SINIR}) ulaşıldı.")
    if len(kuyruk.hazir_metin(g)) > kuyruk.LIMITLER["facebook"]:
        raise YazmaHatasi("Metin Facebook için çok uzun.")


def onizle(gid, ortam=None, dizin=None, simdi=None, loopback=True, zaman_fn=time.time):
    """1. adım: ne yayınlanacağını ve tek kullanımlık jetonu döner (hiçbir şey yazmaz)."""
    ortam = os.environ if ortam is None else ortam
    g = _gonderi(gid, dizin)
    _kontrol(g, ortam, dizin, simdi, loopback)
    metin = kuyruk.hazir_metin(g)
    bitis = int(zaman_fn()) + JETON_OMRU_SN
    return {"id": gid, "metin": metin, "sayfa_id": ortam.get("META_SAYFA_ID", "").strip(), "jeton": f"{bitis}.{_imza(gid, metin, bitis)}",
            "uyari": "Onaylarsanız bu metin Facebook Sayfanızda HEMEN herkese açık yayınlanır. Görsel eklenmez."}


def _http_post(url, basliklar, govde):
    """Yeniden denemesiz tek POST (çift paylaşımı önlemek için). (kod, bayt) döner; belirsiz hatalarda ConnectionError."""
    istek = urllib.request.Request(url, data=govde, headers=basliklar, method="POST")
    try:
        with urllib.request.urlopen(istek, timeout=ZAMAN_ASIMI) as y:
            return y.status, y.read(200000)
    except urllib.error.HTTPError as e:
        return e.code, (e.read(200000) if hasattr(e, "read") else b"")
    except (urllib.error.URLError, TimeoutError, socket.timeout, OSError) as e:
        raise ConnectionError(type(e).__name__) from e


def yayinla(gid, jeton, ortam=None, dizin=None, simdi=None, loopback=True, http_post=_http_post, zaman_fn=time.time):
    """2. adım: jeton önizlenen metne bağlıysa Facebook'ta yayınlar ve gönderiyi 'yayinlandi' yapar."""
    ortam = os.environ if ortam is None else ortam
    simdi = simdi or datetime.now()
    g = _gonderi(gid, dizin)
    _kontrol(g, ortam, dizin, simdi, loopback)
    metin = kuyruk.hazir_metin(g)
    try:
        bitis_s, imza = str(jeton).split(".", 1)
        bitis = int(bitis_s)
    except ValueError:
        raise YazmaHatasi("Geçersiz onay jetonu: önce önizleme yapın.")
    if bitis < zaman_fn():
        raise YazmaHatasi("Onay jetonunun süresi doldu: önizlemeyi yenileyin.")
    if not hmac.compare_digest(imza, _imza(gid, metin, bitis)):
        raise YazmaHatasi("Metin önizlemeden sonra değişmiş ya da jeton geçersiz: önizlemeyi yenileyin.")
    if gid in _ISLEMDE:
        raise YazmaHatasi("Bu gönderi şu an yayınlanıyor.")
    _ISLEMDE.add(gid)
    sayfa, anahtar = ortam["META_SAYFA_ID"].strip(), ortam["META_YAZMA_ANAHTARI"].strip()
    kayit = {"gonderi": gid, "sayfa": sayfa, "metin_ozeti": _ozet(metin), "uzunluk": len(metin)}
    try:
        try:
            kod, ham = http_post(f"https://{HOST}/{SURUM}/{urllib.parse.quote(sayfa, safe='')}/feed",
                                 {"Authorization": f"Bearer {anahtar}", "Content-Type": "application/x-www-form-urlencoded", "Accept": "application/json"},
                                 urllib.parse.urlencode({"message": metin}).encode("utf-8"))
        except ConnectionError as e:
            _isaretle_belirsiz(gid, dizin)
            _gunluk_yaz({**kayit, "sonuc": "belirsiz", "neden": str(e)[:80]}, dizin, simdi)
            raise YazmaHatasi("Bağlantı yarıda kesildi: gönderi yayınlanmış olabilir. Facebook sayfanızı kontrol edin; "
                              "yayınlandıysa 'Yayınlandı', değilse 'Reddet' deyin. Otomatik yeniden deneme yapılmaz.")
        if kod == 200:
            try:
                pid = str(json.loads(ham.decode("utf-8")).get("id") or "")
            except (ValueError, UnicodeDecodeError, AttributeError):
                pid = ""
            kuyruk.durum_degistir(gid, "yayinlandi", baglanti=(f"https://www.facebook.com/{urllib.parse.quote(pid)}" if pid else None), simdi=simdi, dizin=dizin)
            _gunluk_yaz({**kayit, "sonuc": "tamam", "yayin_id": pid}, dizin, simdi)
            return {"durum": "tamam", "yayin_id": pid}
        if kod in (400, 401, 403):
            _gunluk_yaz({**kayit, "sonuc": "reddedildi", "http": kod}, dizin, simdi)
            raise YazmaHatasi(f"Facebook yazmayı reddetti (HTTP {kod}): yazma anahtarının süresini ve pages_manage_posts iznini kontrol edin. Hiçbir şey yayınlanmadı.")
        _isaretle_belirsiz(gid, dizin)
        _gunluk_yaz({**kayit, "sonuc": "belirsiz", "http": kod}, dizin, simdi)
        raise YazmaHatasi(f"Facebook beklenmeyen yanıt verdi (HTTP {kod}): gönderi yayınlanmış olabilir, sayfanızı kontrol edin.")
    finally:
        _ISLEMDE.discard(gid)


def _isaretle_belirsiz(gid, dizin):
    with oneriler._kilitli(dizin):
        veri = oneriler._oku(kuyruk.DOSYA, dizin, {}) or {}
        for g in veri.get("gonderiler", []):
            if g["id"] == gid:
                g["yayin_denemesi"] = "belirsiz"
        oneriler._yaz(kuyruk.DOSYA, veri, dizin)
