#!/usr/bin/env python3
"""Pazaryeri API bağlantıları: anahtarları formdan yaz-yalnız gir + "Bağlantıyı test et". Yalnız stdlib.

Amaç: `.env` dosyasını elle düzenlemeden anahtarları girmek ve gerçekten çalışıp çalışmadığını görmek (kimlik hatası mı, uç bulunamadı mı, ağ mı).

GÜVENLİK TASARIMI (sırlar):
- Anahtar DEĞERLERİ asla geri döndürülmez, loglanmaz, hata mesajına yazılmaz: arayüz yalnız "dolu / boş" görür (alanlar yaz-yalnızdır).
- Yalnız beyaz listedeki anahtar adları yazılır (kanal tanımlarından); başka bir .env satırına dokunulmaz, yorumlar ve diğer satırlar korunur.
- Değer doğrulanır: satır sonu/kontrol karakteri (başka satır enjekte etme), tırnakla başlama, aşırı uzunluk, biçim (UUID/rakam) reddedilir.
- Yazım atomiktir (geçici dosya + replace); `.env` kopyası/yedeği ÜRETİLMEZ (düz metin sır kopyası bırakmamak için) ve zip yedeğine girmez.
- Sunucu ağa açıksa (loopback değil) formdan sır yazılamaz: ortam değişkeni olarak tanımlayın (Coolify vb.).
- Test sondası yalnız OKUMA yapar (kanalın tek kayıtlık liste ucu); POST yalnız token alma gibi izinli uçlarda.
"""
import json
import os
import re
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ortak  # noqa: E402
from baglayicilar import amazon, hepsiburada, meta, meta_reklam, n11, ozon, pazarama, trendyol  # noqa: E402
from baglayicilar.temel import BaglayiciHatasi  # noqa: E402

KOK = ortak.KOK                 # kod kökü (bağlayıcı betikleri)
ENV_KOK = ortak.DATA_KOK        # .env'in yazıldığı kök (Docker'da kalıcı disk)
MAKS_DEGER = 2000
MAKS_ANAHTAR_ISTEK = 12
_SAYI = re.compile(r"^\d{1,20}$")


class BaglantiHatasi(Exception):
    pass


def _a(anahtar, etiket, gizli=True, biçim=None, zorunlu=True):
    return {"anahtar": anahtar, "etiket": etiket, "gizli": gizli, "bicim": biçim, "zorunlu": zorunlu}


KANALLAR = {
    "trendyol": {"ad": "Trendyol", "yardim": "Trendyol Partner → Hesap Bilgilerim → Entegrasyon Bilgileri: Satıcı ID, API Key, API Secret. Mümkünse yalnız okuma yetkili anahtar.",
                 "alanlar": [_a("TRENDYOL_SATICI_ID", "Satıcı ID", False, "rakam"), _a("TRENDYOL_API_KEY", "API Key"), _a("TRENDYOL_API_SECRET", "API Secret")]},
    "hepsiburada": {"ad": "Hepsiburada", "yardim": "Hepsiburada Merchant → Entegrasyon: Merchant ID (UUID), Servis Anahtarı ve entegrasyon kullanıcı adınız.",
                    "alanlar": [_a("HEPSIBURADA_MERCHANT_ID", "Merchant ID (UUID)", False, "uuid"), _a("HEPSIBURADA_SERVIS_ANAHTARI", "Servis anahtarı"),
                                _a("HEPSIBURADA_KULLANICI_ADI", "Entegrasyon kullanıcı adı", False)]},
    "n11": {"ad": "N11", "yardim": "N11 mağaza paneli → Hesabım → API Hesapları: API anahtarı ve gizli anahtar.",
            "alanlar": [_a("N11_API_KEY", "API Key"), _a("N11_API_SECRET", "API Secret")]},
    "pazarama": {"ad": "Pazarama", "yardim": "Pazarama İş Ortağım → Hesabım → Entegrasyon Bilgileri: 'API Key' alanı Client ID, 'API Secret' alanı Client Secret olarak girilir (Secret yalnız bir kez gösterilir).",
                 "alanlar": [_a("PAZARAMA_CLIENT_ID", "API Key (Client ID)"), _a("PAZARAMA_CLIENT_SECRET", "API Secret (Client Secret)")]},
    "amazon": {"ad": "Amazon.com.tr (SP-API)", "yardim": "Amazon Seller Central → Uygulamalar (SP-API): LWA Client ID/Secret, Refresh Token ve Satıcı ID. Yalnız okuma rolleri verin.",
               "alanlar": [_a("AMAZON_SP_CLIENT_ID", "LWA Client ID"), _a("AMAZON_SP_CLIENT_SECRET", "LWA Client Secret"), _a("AMAZON_SP_REFRESH_TOKEN", "Refresh Token"),
                           _a("AMAZON_TR_SELLER_ID", "Satıcı ID", False), _a("AMAZON_SP_MARKETPLACE_ID", "Pazar yeri ID (boşsa Türkiye)", False, zorunlu=False)]},
    "ozon": {"ad": "Ozon", "yardim": "Ozon satıcı kabini → Ayarlar → API anahtarları: Client ID ve (salt okunur) API Key. Ozon Global hesabının bu API'yi kullandığı doğrulanmadı.",
             "alanlar": [_a("OZON_CLIENT_ID", "Client ID", False), _a("OZON_API_KEY", "API Key")]},
    "meta": {"ad": "Facebook / Instagram (Meta)", "yardim": "Meta geliştirici hesabında uygulama oluşturup Facebook Sayfası için Sayfa Erişim Anahtarı alın (izinler: pages_read_engagement; Instagram için instagram_basic). Yazma izni İSTEMEYİN: sistem yalnız okur. Sayfa ID'si sayfanın Hakkında bölümündedir; Instagram işletme hesabı ID'si isteğe bağlıdır.",
             "alanlar": [_a("META_SAYFA_ID", "Facebook Sayfa ID", False, "rakam"), _a("META_SAYFA_ANAHTARI", "Sayfa Erişim Anahtarı"),
                         _a("META_INSTAGRAM_ID", "Instagram işletme hesabı ID (isteğe bağlı)", False, "rakam", zorunlu=False),
                         _a("META_YAZMA_ANAHTARI", "Yayın yetkili anahtar (isteğe bağlı: pages_manage_posts; girilirse Yayın sekmesinde 'Facebook'ta yayınla' açılır)", zorunlu=False)]},
    "meta_reklam": {"ad": "Meta Reklamlar (Facebook/Instagram Ads)", "yardim": "Meta Business → Reklam hesabı kimliği (yalnız rakamlar, act_ yazmayın) ve yalnız `ads_read` izinli anahtar. Kampanyayı değiştirme izni (ads_management) İSTEMEYİN: sistem yalnız okur. Satışlarınız pazaryerinde oluyorsa Meta satın alma görmez; ROAS bu durumda hesaplanmaz.",
                    "alanlar": [_a("META_REKLAM_HESAP_ID", "Reklam hesabı ID (rakamlar)", False, "rakam"), _a("META_REKLAM_ANAHTARI", "Reklam okuma anahtarı (ads_read)")]},
}
IZINLI_ANAHTARLAR = {a["anahtar"] for k in KANALLAR.values() for a in k["alanlar"]}


def _alan(anahtar):
    for k in KANALLAR.values():
        for a in k["alanlar"]:
            if a["anahtar"] == anahtar:
                return a
    return None


def dolu_mu(ortam, anahtar):
    return bool(str(ortam.get(anahtar, "")).strip())


def durum(ortam=None):
    """Arayüz için: DEĞER İÇERMEZ, yalnız dolu/boş."""
    ortam = ortam if ortam is not None else os.environ
    sonuc = []
    for kanal, t in KANALLAR.items():
        alanlar = [{"anahtar": a["anahtar"], "etiket": a["etiket"], "gizli": a["gizli"], "zorunlu": a["zorunlu"], "dolu": dolu_mu(ortam, a["anahtar"])} for a in t["alanlar"]]
        sonuc.append({"kanal": kanal, "ad": t["ad"], "yardim": t["yardim"], "alanlar": alanlar,
                      "hazir": all(x["dolu"] for x in alanlar if x["zorunlu"])})
    return {"kanallar": sonuc, "env_dosyasi": os.path.isfile(os.path.join(KOK, ".env"))}


def _dogrula(anahtar, deger):
    a = _alan(anahtar)
    if a is None:
        raise BaglantiHatasi(f"{anahtar}: izin verilen bir anahtar değil")
    if not isinstance(deger, str):
        raise BaglantiHatasi(f"{anahtar}: metin olmalı")
    v = deger.strip()
    if len(v) > MAKS_DEGER:
        raise BaglantiHatasi(f"{anahtar}: en çok {MAKS_DEGER} karakter")
    if re.search(r"[\x00-\x1f\x7f]", v):
        raise BaglantiHatasi(f"{anahtar}: satır sonu/kontrol karakteri içeremez")
    if v[:1] in ("'", '"', "`"):
        raise BaglantiHatasi(f"{anahtar}: tırnak ile başlayamaz (değeri tırnaksız yazın)")
    if a["bicim"] == "rakam" and not _SAYI.match(v):
        raise BaglantiHatasi(f"{anahtar}: yalnız rakam olmalı")
    if a["bicim"] == "uuid" and not hepsiburada.UUID_DESENI.match(v):
        raise BaglantiHatasi(f"{anahtar}: UUID biçiminde olmalı (xxxxxxxx-xxxx-xxxx-xxxx-xxxxxxxxxxxx)")
    return v


def yaz(degerler, sil=(), kok=None, ortam=None, loopback=True):
    """Beyaz listedeki anahtarları .env'e yazar. Boş değer = DEĞİŞTİRME (alanlar yaz-yalnızdır); silmek için `sil`. Döner: durum (değersiz)."""
    kok = kok or ENV_KOK
    ortam = ortam if ortam is not None else os.environ
    if not loopback:
        raise BaglantiHatasi("Sunucu ağa açık ve bağlantı güvenli değil: anahtar yazmak için OFIS_PAROLA tanımlı olmalı ve adrese https ile (Coolify/ters vekil) bağlanılmalı. "
                             "Alternatif: anahtarları ortam değişkeni olarak tanımlayın.")
    if not isinstance(degerler, dict) or not isinstance(sil, (list, tuple)):
        raise BaglantiHatasi("degerler nesne, sil liste olmalı")
    if len(degerler) + len(sil) > MAKS_ANAHTAR_ISTEK:
        raise BaglantiHatasi(f"tek istekte en çok {MAKS_ANAHTAR_ISTEK} anahtar")
    yeni = {}
    for k, v in degerler.items():
        if isinstance(v, str) and not v.strip():
            if k not in IZINLI_ANAHTARLAR:
                raise BaglantiHatasi(f"{str(k)[:40]}: izin verilen bir anahtar değil")
            continue
        yeni[k] = _dogrula(k, v)
    for k in sil:
        if k not in IZINLI_ANAHTARLAR:
            raise BaglantiHatasi(f"{str(k)[:40]}: izin verilen bir anahtar değil")
    if not yeni and not sil:
        return durum(ortam)
    yol = os.path.join(kok, ".env")
    try:
        with open(yol, encoding="utf-8") as f:
            satirlar = f.read().splitlines()
    except FileNotFoundError:
        satirlar = []
    except OSError as e:
        raise BaglantiHatasi(f".env okunamadı ({type(e).__name__})") from e

    def indeks(k):
        rx = re.compile(r"^\s*(export\s+)?" + re.escape(k) + r"\s*=")
        return [i for i, s in enumerate(satirlar) if rx.match(s)]

    eklenecek = []
    for k, v in yeni.items():
        idx = indeks(k)
        if idx:
            satirlar[idx[0]] = f"{k}={v}"
            for i in reversed(idx[1:]):          # yinelenen eski tanımları temizle (çelişmesin)
                del satirlar[i]
        else:
            eklenecek.append(f"{k}={v}")
    for k in sil:
        for i in reversed(indeks(k)):
            del satirlar[i]
    if eklenecek:
        if satirlar and satirlar[-1].strip():
            satirlar.append("")
        if not any("Bağlantılar sayfasından" in s for s in satirlar):
            satirlar.append("# --- Bağlantılar sayfasından eklendi ---")
        satirlar.extend(eklenecek)
    gecici = yol + ".tmp"
    try:
        with open(gecici, "w", encoding="utf-8", newline="\n") as f:
            f.write("\n".join(satirlar) + "\n")
        os.replace(gecici, yol)
    except OSError as e:
        try:
            os.remove(gecici)
        except OSError:
            pass
        raise BaglantiHatasi(f".env yazılamadı ({type(e).__name__})") from e
    for k, v in yeni.items():
        ortam[k] = v
    for k in sil:
        ortam.pop(k, None)
    return durum(ortam)


# ---------- bağlantı testi (yalnız okuma) ----------

def _sonda_trendyol(e, h, u):
    ist = trendyol.Istemci(e["TRENDYOL_SATICI_ID"], e["TRENDYOL_API_KEY"], e["TRENDYOL_API_SECRET"], http_al=h, uyku=u)
    return ist.al(trendyol.YOL_URUN, {"page": 0, "size": 1, "approved": "true"})


def _sonda_hepsiburada(e, h, u):
    ist = hepsiburada.Istemci(e["HEPSIBURADA_MERCHANT_ID"], e["HEPSIBURADA_SERVIS_ANAHTARI"], e["HEPSIBURADA_KULLANICI_ADI"], http_al=h, uyku=u)
    return ist.al(hepsiburada.URL_LISTELEME, {"offset": 0, "limit": 1}, "listeleme")


def _sonda_n11(e, h, u):
    return n11.Istemci(e["N11_API_KEY"], e["N11_API_SECRET"], http_al=h, uyku=u).al(n11.URL_URUN, {"page": 0, "size": 1}, "urun")


def _sonda_pazarama(e, h, u):
    return pazarama.Istemci(e["PAZARAMA_CLIENT_ID"], e["PAZARAMA_CLIENT_SECRET"], http_al=h, uyku=u).al(pazarama.URL_URUN, {"Page": 1, "Size": 1}, "urun")


def _sonda_amazon(e, h, u):
    ist = amazon.Istemci(e["AMAZON_SP_CLIENT_ID"], e["AMAZON_SP_CLIENT_SECRET"], e["AMAZON_SP_REFRESH_TOKEN"], e["AMAZON_TR_SELLER_ID"],
                         (e.get("AMAZON_SP_MARKETPLACE_ID") or "").strip() or amazon.VARSAYILAN_PAZAR, http_al=h, uyku=u)
    import urllib.parse
    return ist.al(amazon.URL_LISTELEME.format(satici=urllib.parse.quote(ist.satici, safe="")),
                  {"marketplaceIds": ist.pazar, "pageSize": 1, "includedData": "summaries"}, "listeleme")


def _sonda_ozon(e, h, u):
    return ozon.Istemci(e["OZON_CLIENT_ID"], e["OZON_API_KEY"], http_al=h, uyku=u).sorgu(
        ozon.URL_URUN_LISTE, {"filter": {"visibility": "ALL"}, "last_id": "", "limit": 1}, "urun_liste")


def _sonda_meta(e, h, u):
    return meta.Istemci(e["META_SAYFA_ID"], e["META_SAYFA_ANAHTARI"], http_al=h, uyku=u).graf(e["META_SAYFA_ID"], {"fields": "name"}, "facebook_profil")


def _sonda_meta_reklam(e, h, u):
    return meta_reklam.Istemci(e["META_REKLAM_HESAP_ID"], e["META_REKLAM_ANAHTARI"], http_al=h, uyku=u).graf("act_" + e["META_REKLAM_HESAP_ID"].strip(), {"fields": "name,currency"}, "reklam_hesap")


SONDALAR = {"meta_reklam": _sonda_meta_reklam, "meta": _sonda_meta, "trendyol": _sonda_trendyol, "hepsiburada": _sonda_hepsiburada, "n11": _sonda_n11, "pazarama": _sonda_pazarama, "amazon": _sonda_amazon, "ozon": _sonda_ozon}


def _arindir(mesaj, ortam):
    """Hata mesajından olası anahtar değerlerini siler (savunma amaçlı; bağlayıcı mesajları zaten değer içermez)."""
    for k in IZINLI_ANAHTARLAR:
        v = str(ortam.get(k, "")).strip()
        if len(v) >= 6:
            mesaj = mesaj.replace(v, "***")
    return mesaj[:300]


def test(kanal, ortam=None, http_al=None, uyku=time.sleep):
    """Tek kanal için salt-okuma bağlantı testi. Döner: {"kanal", "durum", "mesaj"}; durum: tamam | anahtar_eksik | kimlik_hatasi | uc_bulunamadi | baglanti_hatasi | hata."""
    ortam = ortam if ortam is not None else os.environ
    if kanal not in KANALLAR:
        raise BaglantiHatasi("bilinmeyen kanal")
    eksik = [a["etiket"] for a in KANALLAR[kanal]["alanlar"] if a["zorunlu"] and not dolu_mu(ortam, a["anahtar"])]
    if eksik:
        return {"kanal": kanal, "durum": "anahtar_eksik", "mesaj": "Eksik alanlar: " + ", ".join(eksik)}
    try:
        yanit = SONDALAR[kanal](ortam, http_al, uyku)
    except BaglayiciHatasi as e:
        m = _arindir(str(e), ortam)
        dusuk = m.lower()
        if "kimlik reddedildi" in dusuk or "http 401" in dusuk or "http 403" in dusuk:
            return {"kanal": kanal, "durum": "kimlik_hatasi", "mesaj": "Kimlik reddedildi: anahtar/secret yanlış, süresi dolmuş ya da API yetkisi kapalı olabilir. (" + m + ")"}
        if "http 404" in dusuk or "http 410" in dusuk or "http 400" in dusuk:
            return {"kanal": kanal, "durum": "uc_bulunamadi",
                    "mesaj": f"Uç yolu/istek biçimi kabul edilmedi. Bu bağlayıcının uçları doğrulanmamış olabilir: `python baglayicilar/{kanal}.py --sema` çıktısını paylaşın. ({m})"}
        if "ağ hatası" in dusuk:
            return {"kanal": kanal, "durum": "baglanti_hatasi", "mesaj": "Sunucuya ulaşılamadı (internet, güvenlik duvarı ya da servis geçici olarak kapalı). (" + m + ")"}
        return {"kanal": kanal, "durum": "hata", "mesaj": m}
    except Exception as e:  # beklenmeyen: mesajı arındırıp bildir
        return {"kanal": kanal, "durum": "hata", "mesaj": f"{type(e).__name__}: {_arindir(str(e), ortam)}"}
    return {"kanal": kanal, "durum": "tamam", "mesaj": "Bağlantı çalışıyor: kimlik kabul edildi ve yanıt alındı.", "yanit_turu": type(yanit).__name__}


# ---------- ilk veriyi çek ----------

CEKIM_ZAMAN_ASIMI = 240
OZET_ALANLARI = ("olusturma", "siparis_paketi", "gecerli_paket", "iptal_paket", "iade_paket", "gecerli_ciro_tl", "bekleyen_soru")


def _calistir(komut, zaman_asimi, ortam):
    try:
        s = subprocess.run(komut, cwd=KOK, capture_output=True, text=True, timeout=zaman_asimi, env=ortam)
        return s.returncode, (s.stdout + s.stderr)[-300:]
    except (subprocess.TimeoutExpired, OSError) as e:
        return -1, type(e).__name__


def cek(kanal, ortam=None, calistir=_calistir, veri_kok=None):
    """Kanal bağlayıcısını bir kez çalıştırır (salt okuma) ve veri/<kanal>/ozet.json'dan yalnız sayıları döndürür."""
    if kanal not in KANALLAR:
        raise BaglantiHatasi("Bilinmeyen kanal.")
    ortam = os.environ if ortam is None else ortam
    eksik = [a["etiket"] for a in KANALLAR[kanal]["alanlar"] if a["zorunlu"] and not str(ortam.get(a["anahtar"], "")).strip()]
    if eksik:
        return {"kanal": kanal, "durum": "anahtar_eksik", "mesaj": "Önce şu alanları kaydedin: " + ", ".join(eksik) + "."}
    betik = os.path.join(KOK, "baglayicilar", f"{kanal}.py")
    kod, cikti = calistir([sys.executable, betik], CEKIM_ZAMAN_ASIMI, dict(ortam))
    if kod != 0:
        return {"kanal": kanal, "durum": "hata", "mesaj": "Çekim başarısız: " + _arindir(cikti, ortam) + " — önce \"Bağlantıyı test et\" deneyin."}
    yol = os.path.join(veri_kok or ortak.VERI_DIZINI, kanal, "ozet.json")
    try:
        with open(yol, encoding="utf-8") as f:
            oz = json.load(f)
    except (OSError, ValueError):
        return {"kanal": kanal, "durum": "hata", "mesaj": "Çekim bitti ama özet dosyası okunamadı."}
    if kanal == "meta_reklam":
        t = oz.get("toplam") or {}
        return {"kanal": kanal, "durum": "tamam", "mesaj": "Veri çekildi (yalnız okuma).",
                "ozet": {"reklam": {"harcama": t.get("harcama"), "tiklama": t.get("tiklama"), "satin_alma": t.get("satin_alma"), "roas": t.get("roas"),
                                    "kampanya": oz.get("kampanya_sayisi"), "izleme_yok": oz.get("izleme_yok"), "para_birimleri": oz.get("para_birimleri")}}}
    if kanal == "meta":
        sosyal = {p: {k: oz[p].get(k) for k in ("takipci", "gonderi_sayisi", "ortalama_etkilesim", "son_gonderi_yas_gun", "sessiz")} for p in ("facebook", "instagram") if isinstance(oz.get(p), dict)}
        return {"kanal": kanal, "durum": "tamam", "mesaj": "Veri çekildi (yalnız okuma).", "ozet": {"sosyal": sosyal}}
    sayilar = {k: oz[k] for k in OZET_ALANLARI if k in oz}
    sayilar["urun_sorunlu"] = len(oz.get("onaysiz_urun") or [])
    sayilar["dusuk_stok"] = len(oz.get("dusuk_stok") or [])
    return {"kanal": kanal, "durum": "tamam", "mesaj": "Veri çekildi (yalnız okuma). Sayılar Durum panelinde görünür.", "ozet": sayilar}
