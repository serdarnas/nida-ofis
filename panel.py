#!/usr/bin/env python3
"""Durum paneli veri toplayıcı: kurulum kontrol listesi + tüm sistemlerin tek bakışta durumu. Yalnız stdlib, YALNIZ OKUR (dosyalar), ağ/model yok.

`GET /api/panel` ve `on-yuz/panel.html` bunu kullanır. Elle: `python panel.py` (özet metin).
Güvenlik: yalnız sayaçlar, durumlar ve dosya adları döner; API anahtarı/parola/IBAN gibi DEĞERLER asla okunup döndürülmez
(ortam değişkenleri için yalnız "dolu mu" bilgisi). Bir bölümün dosyası bozuksa o bölüm {"hata": ...} döner, panel çökmez.
"""
import csv
import json
import os
import shutil
import sys
from datetime import datetime

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ortak  # noqa: E402
import oneriler  # noqa: E402
import teklif  # noqa: E402
import yedek  # noqa: E402
import zamanlayici  # noqa: E402

KOK = ortak.KOK
KANALLAR = zamanlayici.KANALLAR
KANAL_TURU = {**{k: "api" for k in zamanlayici.API_KANALLARI}, **{k: "rapor" for k in zamanlayici.RAPOR_KANALLARI}, "nidazeytin": "site"}
ONEM = {"yuksek": 0, "orta": 1, "dusuk": 2}


def _alt(kok, ad):
    """Varsayılan kökte çalışma dizinleri kalıcı veri kökünü (OFIS_DATA_DIR) izler; test/özel kökte kok/ad."""
    if os.path.abspath(kok) == os.path.abspath(ortak.KOK):
        return {"veri": ortak.VERI_DIZINI, "durum": ortak.DURUM_DIZINI, "cikti": ortak.CIKTI_DIZINI}[ad]
    return os.path.join(kok, ad)


def _veri_kok(kok):
    """Kök dizin dosyaları (zamanlama.json, yedekler/) varsayılan kökte kalıcı veri kökünü izler; test/özel kökte kok."""
    return ortak.DATA_KOK if os.path.abspath(kok) == os.path.abspath(ortak.KOK) else kok


def _json(yol):
    try:
        with open(yol, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def _yas_saat(iso, simdi):
    try:
        t = datetime.fromisoformat(str(iso))
        t = t.replace(tzinfo=None) if t.tzinfo else t
        return round(max((simdi - t).total_seconds() / 3600, 0.0), 1)
    except (TypeError, ValueError):
        return None


def _korumali(fn):
    def sarmal(*a, **k):
        try:
            return fn(*a, **k)
        except Exception as e:   # tek bölümün hatası paneli düşürmesin
            return {"hata": f"{type(e).__name__}: {str(e)[:120]}"}
    return sarmal


def _katalog(veri):
    for ad in ("urunler.local.csv", "urunler.csv"):
        yol = os.path.join(veri, ad)
        if os.path.isfile(yol):
            with open(yol, encoding="utf-8-sig", newline="") as f:
                satirlar = [r for r in csv.DictReader(f) if (r.get("sku") or "").strip()]
            dolu = lambda a: sum(1 for r in satirlar if str(r.get(a) or "").strip())  # noqa: E731
            return {"dosya": ad, "urun": len(satirlar), "maliyet": dolu("birim_maliyet_tl"), "ambalaj": dolu("ambalaj_maliyet_tl"),
                    "stok": dolu("stok_adet"), "min_stok": dolu("min_stok"), "kdv": dolu("kdv_orani"), "barkod": dolu("barkod")}
    return {"dosya": None, "urun": 0, "maliyet": 0, "ambalaj": 0, "stok": 0, "min_stok": 0, "kdv": 0, "barkod": 0}


@_korumali
def kurulum(kok, ortam, simdi):
    veri, ayarlar = _alt(kok, "veri"), []
    k = _katalog(veri)
    n = max(k["urun"], 1)
    ayarlar.append({"id": "katalog", "ad": "Ürün kataloğu", "tamam": k["urun"] > 0 and k["dosya"] == "urunler.local.csv",
                    "ayrinti": f"{k['urun']} ürün ({k['dosya'] or 'dosya yok'})" if k["dosya"] else "katalog yok",
                    "adim": "`python baglayicilar/site_xml.py --katalog` ile siteden ürünleri al (veri/urunler.local.csv oluşur)."})
    ayarlar.append({"id": "maliyet", "ad": "Birim maliyetler", "tamam": k["urun"] > 0 and k["maliyet"] >= 0.9 * n,
                    "ayrinti": f"{k['maliyet']}/{k['urun']} ürünün maliyeti dolu",
                    "adim": "veri/urunler.local.csv içine birim_maliyet_tl ve ambalaj_maliyet_tl girin (marj, teklif ve fiyat analizi buna bağlı).", "baglanti": "/kurulum.html#katalog"})
    ayarlar.append({"id": "stok", "ad": "Ana stok", "tamam": k["urun"] > 0 and k["stok"] >= 0.9 * n,
                    "ayrinti": f"{k['stok']}/{k['urun']} ürünün ana stoğu dolu (min stok: {k['min_stok']})",
                    "adim": "stok_adet ve min_stok sütunlarını doldurun (stok senkronu için). Sitedeki stok sayıları ana stok değildir.", "baglanti": "/kurulum.html#katalog"})
    analiz = _json(os.path.join(veri, "analiz.json"))
    ayarlar.append({"id": "analiz_ayar", "ad": "Marj varsayımları (veri/analiz.json)",
                    "tamam": bool(analiz and analiz.get("komisyon_orani") and analiz.get("kargo_tarifesi")),
                    "ayrinti": ("yok" if analiz is None else f"komisyon: {len(analiz.get('komisyon_orani') or {})} kanal, kargo tarifesi: {len(analiz.get('kargo_tarifesi') or {})} kanal"),
                    "adim": "Kanal komisyonlarını ve kargo tarifelerini girin (Kurulum sayfası veri/analiz.json'ı yazar).", "baglanti": "/kurulum.html#analiz"})
    ayarlar.append({"id": "teklif_ayar", "ad": "B2B teklif politikası (veri/teklif.json)", "tamam": os.path.isfile(os.path.join(veri, "teklif.json")),
                    "ayrinti": "var" if os.path.isfile(os.path.join(veri, "teklif.json")) else "yok (teklif hazırlanamaz)",
                    "adim": "B2B marj ve kademe politikanızı girin (Kurulum sayfası veri/teklif.json'ı yazar).", "baglanti": "/kurulum.html#teklif"})
    api = {}
    for kanal, anahtarlar in zamanlayici.API_KANALLARI.items():
        api[kanal] = all(str(ortam.get(a, "")).strip() for a in anahtarlar)
    ayarlar.append({"id": "api", "ad": "Pazaryeri API anahtarları (.env)", "tamam": any(api.values()),
                    "ayrinti": ", ".join(f"{a}: {'dolu' if v else 'boş'}" for a, v in api.items()),
                    "adim": "Bağlantılar sayfasında en az bir kanalın anahtarını girin ve \"Bağlantıyı test et\" ile doğrulayın.", "baglanti": "/baglantilar.html"})
    z = zamanlayici.ayar_yukle(os.path.join(_veri_kok(kok), "zamanlama.json"), os.path.join(kok, "zamanlama.example.json"))
    var = os.path.isfile(os.path.join(_veri_kok(kok), "zamanlama.json"))
    ayarlar.append({"id": "zamanlayici", "ad": "Zamanlayıcı", "tamam": bool(z.get("etkin")) and var,
                    "ayrinti": ("etkin" if z.get("etkin") else "kapalı") + (", model görevleri açık" if z["model_gorevleri"]["etkin"] else ", yalnız öneri modu"),
                    "adim": "zamanlama.example.json'ı zamanlama.json olarak kopyalayıp \"etkin\": true yapın (önce yalnız öneri modunda birkaç gün bırakın)."})
    y = yedek.son_yedek(_veri_kok(kok), simdi=simdi)
    ayarlar.append({"id": "yedek", "ad": "Yedek (gerçek veri git'te değil)", "tamam": bool(y["var"] and y["yas_saat"] is not None and y["yas_saat"] <= 24 * 7),
                    "ayrinti": (f"son yedek {y['yas_saat']:.0f} saat önce ({y['adet']} yedek)" if y["var"] else "hiç yedek yok"),
                    "adim": "`python yedek.py` çalıştırın (maliyet, politika, karar defteri ve hafıza zip'e alınır; .env dahil değildir). Zamanlayıcı açıksa günlük otomatik yapılır."})
    return {"maddeler": ayarlar, "tamam": sum(1 for m in ayarlar if m["tamam"]), "toplam": len(ayarlar), "katalog": k}


@_korumali
def kanallar(kok, simdi):
    veri, liste = _alt(kok, "veri"), []
    for kanal in KANALLAR:
        o = _json(os.path.join(veri, kanal, "ozet.json"))
        hatalar = o.get("kaynak_hatalari") or {} if o else {}
        # yalnız "dosya yok" hatası = rapor henüz konmamış (kanal kurulmamış): veri yok say
        if not o or (hatalar and all(str(m).startswith("dosya yok") for m in hatalar.values()) and not o.get("siparis_paketi")):
            liste.append({"kanal": kanal, "tur": KANAL_TURU.get(kanal, "?"), "var": False})
            continue
        tarihler = [_yas_saat(v, simdi) for v in (o.get("dosya_tarihleri") or {}).values()]
        yas = max([t for t in tarihler if t is not None], default=None) if tarihler else _yas_saat(o.get("olusturma"), simdi)
        liste.append({"kanal": kanal, "tur": KANAL_TURU.get(kanal, "?"), "var": True, "yas_saat": yas, "siparis": o.get("siparis_paketi"),
                      "ciro_tl": o.get("gecerli_ciro_tl"), "iptal_orani": o.get("iptal_orani"), "dusuk_stok": len(o.get("dusuk_stok") or []),
                      "onaysiz": len(o.get("onaysiz_urun") or []), "bekleyen_soru": o.get("bekleyen_soru"),
                      "hatalar": sorted((o.get("kaynak_hatalari") or {}).keys()),
                      "para_uyarisi": bool(o.get("para_birimi_dogrulanmadi") or "para biriminde" in str(o.get("not", "")))})
    return liste


@_korumali
def analiz_bolumu(kok):
    o = _json(os.path.join(_alt(kok, "veri"), "analiz", "ozet.json"))
    if not o:
        return {"var": False}
    toplam = {}
    for d in (o.get("marj_durumlari") or {}).values():
        for a, n in d.items():
            toplam[a] = toplam.get(a, 0) + n
    return {"var": True, "olusturma": o.get("olusturma"), "marj": toplam, "zarar": [{"sku": x["sku"], "kanal": x["kanal"], "net_marj_tl": x.get("net_marj_tl")}
                                                                                    for x in (o.get("zarar_edenler") or [])[:5]],
            "fiyat_farki_sayisi": o.get("fiyat_farki_sayisi", 0), "stok_bulgu_sayisi": o.get("stok_bulgu_sayisi", 0),
            "listeleme_sorun_sayisi": o.get("listeleme_sorun_sayisi", 0), "eksik_veri": {k: len(v) for k, v in (o.get("eksik_veri") or {}).items()}}


@_korumali
def finans_bolumu(kok):
    o = _json(os.path.join(_alt(kok, "veri"), "finans", "ozet.json"))
    if not o:
        return {"var": False}
    return {"var": True, "olusturma": o.get("olusturma"), "kanallar": o.get("kanallar"), "mutabakat": o.get("mutabakat_ozeti"), "hatalar": sorted((o.get("hatalar") or {}).keys())}


@_korumali
def karar_bolumu(kok):
    dizin = _alt(kok, "durum")
    l = oneriler.liste(dizin)
    sayim = {d: sum(1 for x in l if x["durum"] == d) for d in oneriler.DURUMLAR}
    bekleyen = [{"id": x["id"], "baslik": x["baslik"], "ajan": x["ajan"], "tur": x["tur"]} for x in sorted(l, key=lambda x: x["olusturma"], reverse=True) if x["durum"] == "bekliyor"][:6]
    return {"sayim": sayim, "bekleyen": bekleyen, "karne": oneriler.karne(l)}


@_korumali
def teklif_bolumu(kok):
    l = teklif.liste(_alt(kok, "durum"))
    return {"toplam": len(l), "son": [{"no": x["no"], "tarih": x["tarih"], "musteri": x["musteri"], "genel_toplam": x["genel_toplam"]} for x in reversed(l[-5:])]}


@_korumali
def site_bolumu(kok, simdi):
    veri = os.path.join(_alt(kok, "veri"), "nidazeytin")
    d, m, o = _json(os.path.join(veri, "denetim.json")), _json(os.path.join(_alt(kok, "cikti"), "merchant", "rapor.json")), _json(os.path.join(veri, "ozet.json"))
    sonuc = {"denetim": {"var": False}, "merchant": {"var": False}, "xml": {"var": False}}
    if d:
        sayim = {}
        for b in d.get("bulgular", []):
            sayim[b["onem"]] = sayim.get(b["onem"], 0) + 1
        sonuc["denetim"] = {"var": True, "yas_saat": _yas_saat(d.get("olusturma"), simdi), "sayfa": d.get("taranan_sayfa"), "kirik_baglanti": len(d.get("kirik_baglantilar") or []),
                            "onem_sayimi": sayim, "ilk": [{"kod": b["kod"], "onem": b["onem"], "sayfa": b["sayfa"]} for b in d.get("bulgular", [])[:6]]}
    if m:
        sonuc["merchant"] = {"var": True, "yas_saat": _yas_saat(m.get("olusturma"), simdi), "beslemede": m.get("beslemede"), "urun_xml": m.get("urun_xml"), "haric": len(m.get("haric") or {}),
                             "uyari": len(m.get("uyarilar") or {}), "gtin_yok": len(m.get("gtin_yok") or []), "stokta_degil": len(m.get("stokta_degil") or []),
                             "bozuk_jsonld": len(m.get("bozuk_jsonld_sayfalar") or [])}
    if o:
        k = o.get("site_kalitesi") or {}
        sonuc["xml"] = {"var": True, "yas_saat": _yas_saat(o.get("olusturma"), simdi), "urun": k.get("urun"), "barkodsuz": len(k.get("barkodsuz") or []),
                        "tek_gorsel": len(k.get("tek_gorsel") or []), "stok_sifir": len(k.get("stok_sifir_aktif") or [])}
    return sonuc


@_korumali
def zamanlayici_bolumu(kok, simdi):
    ayar = zamanlayici.ayar_yukle(os.path.join(_veri_kok(kok), "zamanlama.json"), os.path.join(kok, "zamanlama.example.json"))
    d = _json(os.path.join(_alt(kok, "durum"), "zamanlayici.json")) or {}
    gunluk = os.path.join(_alt(kok, "cikti"), "gunluk")
    son = sorted(os.listdir(gunluk))[-1] if os.path.isdir(gunluk) and os.listdir(gunluk) else None
    return {"etkin": bool(ayar.get("etkin")), "model_gorevleri": bool(ayar["model_gorevleri"]["etkin"]), "cekim_saatleri": ayar["cekim"]["saatler"],
            "ozet_saati": ayar["sabah_ozeti"].get("saat"), "son_tik_yas_saat": _yas_saat(d.get("son_tik"), simdi), "son_gunluk_ozet": son,
            "bugun_model_gorevi": (d.get("model_sayac") or {}).get(simdi.strftime("%Y-%m-%d"), 0)}


@_korumali
def reklam_bolumu(kok, simdi):
    o = _json(os.path.join(_alt(kok, "veri"), "meta_reklam", "ozet.json"))
    if not o:
        return {"var": False}
    t = o.get("toplam") or {}
    return {"var": True, "yas_saat": _yas_saat(o.get("olusturma"), simdi), "gun": o.get("pencere_gun"), "harcama": t.get("harcama"), "roas": t.get("roas"),
            "tiklama": t.get("tiklama"), "satin_alma": t.get("satin_alma"), "para_birimleri": o.get("para_birimleri"), "izleme_yok": bool(o.get("izleme_yok")),
            "dusuk_roas": [{"ad": k.get("ad"), "harcama": k.get("harcama"), "roas": k.get("roas")} for k in (o.get("dusuk_roas_kampanyalar") or [])[:5]]}


@_korumali
def ortam_bolumu(ortam, ag_acik=None, https=None, simdi=None, veri_kok=None, kod_kok=None):
    """Ortam/dağıtım sağlığı (sır değeri YOK, yalnız dolu/boş ve sayaçlar). ag_acik: sunucu loopback dışında mı; https: bu istek https mi (None: bilinmiyor)."""
    veri_kok = veri_kok or ortak.DATA_KOK
    kod_kok = kod_kok or ortak.KOK
    ag_acik = (ortam.get("OFIS_HOST", "127.0.0.1") not in ("127.0.0.1", "localhost", "::1")) if ag_acik is None else ag_acik
    parola = str(ortam.get("OFIS_PAROLA", "")).strip()
    kalici = os.path.abspath(veri_kok) != os.path.abspath(kod_kok)
    yazilabilir = False
    try:
        yol = os.path.join(veri_kok, f".yazma-testi-{os.getpid()}")
        with open(yol, "w", encoding="utf-8") as f:
            f.write("x")
        os.remove(yol)
        yazilabilir = True
    except OSError:
        pass
    try:
        bos_mb = round(shutil.disk_usage(veri_kok).free / 1048576)
    except OSError:
        bos_mb = None
    dolu = lambda *a: all(str(ortam.get(k, "")).strip() for k in a)  # noqa: E731
    o = {"calisma": "ağa açık" if ag_acik else "yerel", "parola": bool(parola), "parola_yeterli": len(parola) >= 12, "https": https,
         "kalici_veri": kalici, "veri_yazilabilir": yazilabilir, "bos_alan_mb": bos_mb, "env_dosyasi": os.path.isfile(os.path.join(veri_kok, ".env")),
         "smtp": dolu("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD"), "llm_anahtari": dolu("EVREN_API_KEY"), "saat_dilimi": ortam.get("TZ") or None,
         "surum": str(ortam.get("SOURCE_COMMIT", ""))[:8] or None, "simdi": (simdi or datetime.now()).isoformat(timespec="seconds")}
    u = []
    if ag_acik and not parola:
        u.append(("yuksek", "Sunucu ağa açık ama OFIS_PAROLA yok: herkes erişebilir."))
    elif ag_acik and not o["parola_yeterli"]:
        u.append(("orta", "OFIS_PAROLA 12 karakterden kısa: güçlü bir parola kullanın."))
    if ag_acik and https is False:
        u.append(("orta", "Bu bağlantı https değil: anahtar girişi ve Facebook yayını kapalı kalır; adrese https ile girin."))
    if ag_acik and not kalici:
        u.append(("yuksek", "Kalıcı veri diski tanımlı değil (OFIS_DATA_DIR): maliyet, karar defteri ve anahtarlar yeniden dağıtımda kaybolur."))
    if not yazilabilir:
        u.append(("yuksek", "Veri klasörüne yazılamıyor: kayıtlar saklanamaz."))
    if bos_mb is not None and bos_mb < 200:
        u.append(("orta", f"Diskte yalnız {bos_mb} MB boş alan var."))
    if ag_acik and not o["llm_anahtari"]:
        u.append(("orta", "EVREN_API_KEY tanımlı değil: ajanlar çalışmaz."))
    o["uyarilar"] = [{"onem": a, "metin": m} for a, m in u]
    return o


@_korumali
def bulgular_bolumu(kok, simdi):
    ayar = zamanlayici.ayar_yukle(os.path.join(_veri_kok(kok), "zamanlama.json"), os.path.join(kok, "zamanlama.example.json"))
    b = zamanlayici.kurallari_degerlendir(ayar, simdi, _alt(kok, "veri"))
    b.sort(key=lambda x: (ONEM.get(x["onem"], 9), x["anahtar"]))
    return {"toplam": len(b), "ilk": [{"onem": x["onem"], "baslik": x["baslik"], "ajan": x["ajan"], "ayrinti": x["ayrinti"][:200]} for x in b[:12]]}


def durum(kok=None, ortam=None, simdi=None, https=None, ag_acik=None):
    kok = kok or KOK
    ortam = ortam if ortam is not None else os.environ
    simdi = simdi or datetime.now()
    d = {"zaman": simdi.isoformat(timespec="seconds"), "kurulum": kurulum(kok, ortam, simdi), "kanallar": kanallar(kok, simdi),
            "analiz": analiz_bolumu(kok), "finans": finans_bolumu(kok), "karar_defteri": karar_bolumu(kok), "teklifler": teklif_bolumu(kok),
            "site": site_bolumu(kok, simdi), "zamanlayici": zamanlayici_bolumu(kok, simdi), "reklam": reklam_bolumu(kok, simdi), "ortam": ortam_bolumu(ortam, ag_acik, https, simdi, veri_kok=(_alt(kok, "veri") if kok != KOK else None)), "bulgular": bulgular_bolumu(kok, simdi)}
    try:
        d["bugun"] = bugun(d)
    except Exception as e:   # liste türetilemese de panel açılsın
        d["bugun"] = {"hata": f"{type(e).__name__}: {str(e)[:120]}"}
    return d


def bugun(d, en_cok=7):
    """Panel verisinden "bugün ne yapmalıyım" listesi: önem sırasıyla en çok `en_cok` iş. Yalnız d'deki sayaçlardan türetilir (ağ/dosya yok)."""
    isler = []

    def ekle(puan, baslik, neden, baglanti=None):
        isler.append({"puan": puan, "baslik": baslik, "neden": neden, "baglanti": baglanti})

    def g(x, *yol, varsayilan=None):
        for k in yol:
            if not isinstance(x, dict) or "hata" in x:
                return varsayilan
            x = x.get(k)
        return varsayilan if x is None else x

    analiz = d.get("analiz") or {}
    zarar = g(analiz, "zarar", varsayilan=[])
    if zarar:
        ekle(100, f"{len(zarar)} üründe zarar var (ilk {min(len(zarar), 5)} listelendi)", "Net marjı negatif ürünlerin fiyatını gözden geçirin; fiyatı siz değiştirirsiniz.", "/panel.html")
    yuksek = sum(1 for b in g(d.get("bulgular"), "ilk", varsayilan=[]) if b.get("onem") == "yuksek")
    if yuksek:
        ekle(90, f"{yuksek} yüksek önemli bulgu", "Kural eşiklerini aşan acil konular 'Dikkat gerektirenler' bölümünde.", "/panel.html")
    bekleyen = g(d.get("karar_defteri"), "sayim", "bekliyor", varsayilan=0)
    if bekleyen:
        ekle(80, f"{bekleyen} öneri kararınızı bekliyor", "Onaylayın ya da reddedin; onayladıklarınızı kendiniz uygulayıp 'uygulandı' işaretleyin.", "/kararlar.html")
    denetim = g(d.get("site"), "denetim", varsayilan={})
    if g(denetim, "kirik_baglanti", varsayilan=0):
        ekle(85, f"Sitede {denetim['kirik_baglanti']} kırık bağlantı", "Müşteri 404 görüyor; ilgili sayfayı düzeltin.", "/panel.html")
    if g(denetim, "onem_sayimi", "yuksek", varsayilan=0):
        ekle(70, f"Site denetiminde {denetim['onem_sayimi']['yuksek']} yüksek önemli bulgu", "Örn. bozuk yapılandırılmış veri ya da yorum; ayrıntı Site bölümünde.", "/panel.html")
    if g(d.get("site"), "merchant", "bozuk_jsonld", varsayilan=0):
        ekle(60, f"{d['site']['merchant']['bozuk_jsonld']} sayfada bozuk ürün verisi (JSON-LD)", "Google Shopping beslemesini etkiler.", "/panel.html")
    for u in g(d.get("ortam"), "uyarilar", varsayilan=[]):
        ekle(95 if u.get("onem") == "yuksek" else 72, "Ortam: " + u["metin"], "Canlı kurulum kontrolü (Durum paneli → Ortam).", "/panel.html")
    dusuk_roas = g(d.get("reklam"), "dusuk_roas", varsayilan=[])
    if dusuk_roas:
        ekle(75, f"{len(dusuk_roas)} reklam kampanyasında ROAS düşük", "Harcamanın önemli kısmı 1'in altında getiri sağlıyor: bütçeyi gözden geçirin (karar sizde; sistem reklama dokunmaz).", "/panel.html")
    dusuk = sum((k.get("dusuk_stok") or 0) for k in (d.get("kanallar") if isinstance(d.get("kanallar"), list) else []) if k.get("var"))
    if dusuk:
        ekle(65, f"{dusuk} üründe stok düşük", "Tedarik/dolum planını ve kanal stoklarını kontrol edin.", "/panel.html")
    eski = [k["kanal"] for k in (d.get("kanallar") if isinstance(d.get("kanallar"), list) else []) if k.get("var") and k.get("tur") == "api" and (k.get("yas_saat") or 0) > 48]
    if eski:
        ekle(55, "Veri güncel değil: " + ", ".join(eski), "48 saatten eski; Bağlantılar'dan 'İlk veriyi çek' ya da zamanlayıcıyı açın.", "/baglantilar.html")
    tamam_degil = [m for m in g(d.get("kurulum"), "maddeler", varsayilan=[]) if not m.get("tamam")]
    for i, m in enumerate(tamam_degil[:3]):
        ekle(50 - i, "Kurulum: " + m["ad"], m["adim"], m.get("baglanti"))
    isler.sort(key=lambda x: -x["puan"])
    return [{k: v for k, v in x.items() if k != "puan"} for x in isler[:en_cok]]


def main():
    d = durum()
    k = d["kurulum"]
    print(f"Kurulum: {k['tamam']}/{k['toplam']} tamam")
    for m in k["maddeler"]:
        print(f"  [{'x' if m['tamam'] else ' '}] {m['ad']}: {m['ayrinti']}")
        if not m["tamam"]:
            print(f"        -> {m['adim']}")
    print(f"Bulgular: {d['bulgular'].get('toplam', '?')} · karar bekleyen öneri: {d['karar_defteri'].get('sayim', {}).get('bekliyor', '?')}")


if __name__ == "__main__":
    main()
