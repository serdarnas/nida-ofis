#!/usr/bin/env python3
"""Zamanlayıcı ve kural motoru (Faz 2): yalnız stdlib. Boşta 0 token.

Ne yapar:
1. Günde birkaç kez (`cekim.saatler`) veri bağlayıcılarını çalıştırır (yalnız anahtarı .env'de olan / raporu güncellenmiş
   kanallar; hepsi salt okuma). BU ADIMDA MODEL ÇAĞRILMAZ.
2. Çekimden sonra `veri/*/ozet.json` dosyalarını KODLA değerlendirir (stok eşiği, iptal oranı, bekleyen soru, bankada
   bulunamayan hakediş, eski veri, bağlayıcı hatası, kampanya takvimi). Bulgu çıkarırsa:
   - `model_gorevleri.etkin: false` (VARSAYILAN): yalnız öneri olarak günlük özete ve olay akışına yazar. 0 token.
   - `model_gorevleri.etkin: true`: ilgili ajana taslak görevi başlatır (günlük üst sınır, aynı konuda bekleme süresi,
     ajan meşgulse sonraki tikte yeniden denenir). Ajanlar yine yalnız TASLAK üretir; yayın/fiyat/mail/ödeme kullanıcıda.
3. `sabah_ozeti.saat`te kodla üretilmiş günlük özeti `cikti/gunluk/<gün>.md` dosyasına yazar.

Ayar: `zamanlama.json` (yoksa `zamanlama.example.json`, o da yoksa güvenli varsayılanlar: `etkin: false`).
Sunucu açıkken `sunucu.py` bunu arka plan iş parçacığı olarak çalıştırır; elle: `python zamanlayici.py --kuru|--simdi`.
"""
import argparse
import hashlib
import json
import os
import subprocess
import sys
import threading
import time
from datetime import date, datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ortak  # noqa: E402
import kuyruk  # noqa: E402
import oneriler  # noqa: E402

KOK = ortak.KOK
AYAR_DOSYASI = os.path.join(ortak.DATA_KOK, "zamanlama.json")
AYAR_ORNEGI = os.path.join(KOK, "zamanlama.example.json")
DURUM_DOSYASI = os.path.join(ortak.DURUM_DIZINI, "zamanlayici.json")
GUNLUK_DIZIN = os.path.join(ortak.CIKTI_DIZINI, "gunluk")
VERI_KOK = ortak.VERI_DIZINI

KANALLAR = ("trendyol", "hepsiburada", "n11", "pazarama", "pttavm", "akilliesnaf", "amazon", "ozon", "temu", "nidazeytin")
KANAL_AJAN = {"trendyol": "pazaryeri-tr", "hepsiburada": "pazaryeri-tr", "n11": "pazaryeri-butik",
              "pazarama": "pazaryeri-butik", "pttavm": "pazaryeri-butik", "akilliesnaf": "pazaryeri-butik",
              "amazon": "global-ihracat", "ozon": "global-ihracat", "temu": "global-ihracat", "nidazeytin": "web-seo"}
API_KANALLARI = {   # kanal -> gerekli .env anahtarları (hepsi dolu değilse çekim atlanır)
    "trendyol": ("TRENDYOL_SATICI_ID", "TRENDYOL_API_KEY", "TRENDYOL_API_SECRET"),
    "hepsiburada": ("HEPSIBURADA_MERCHANT_ID", "HEPSIBURADA_SERVIS_ANAHTARI", "HEPSIBURADA_KULLANICI_ADI"),
    "n11": ("N11_API_KEY", "N11_API_SECRET"),
    "pazarama": ("PAZARAMA_CLIENT_ID", "PAZARAMA_CLIENT_SECRET"),
    "amazon": ("AMAZON_SP_CLIENT_ID", "AMAZON_SP_CLIENT_SECRET", "AMAZON_SP_REFRESH_TOKEN", "AMAZON_TR_SELLER_ID"),
    "ozon": ("OZON_CLIENT_ID", "OZON_API_KEY"),
}
SOSYAL_KANALLARI = {   # sosyal/reklam okuma: kanal -> (gerekli .env anahtarları, bağlayıcı dosyası); satış kuralları bunları görmez
    "meta": (("META_SAYFA_ID", "META_SAYFA_ANAHTARI"), "meta.py"),
    "meta_reklam": (("META_REKLAM_HESAP_ID", "META_REKLAM_ANAHTARI"), "meta_reklam.py"),
}
RAPOR_KANALLARI = ("pttavm", "akilliesnaf", "temu")   # panel raporu: dosya yenilendiyse içe aktarılır
ONEM_SIRASI = {"yuksek": 0, "orta": 1, "dusuk": 2}
MAKS_SKU_PROMPT = 15
CEKIM_ZAMAN_ASIMI = 900

VARSAYILAN = {
    "etkin": False,
    "kontrol_aralik_sn": 60,
    "cekim": {"saatler": ["08:00", "14:00", "20:00"], "kapali_kanallar": []},
    "sabah_ozeti": {"saat": "08:30"},
    "kurallar": {"iptal_orani_esik": 0.08, "iptal_min_paket": 10, "veri_eski_saat": 36, "rapor_eski_saat": 96,
                 "dusuk_stok_ajani": "tedarik-stok"},
    "model_gorevleri": {"etkin": False, "gunluk_ust_sinir": 3, "ayni_konu_bekleme_saat": 24},
    "takvim": [],
}


def _birlestir(taban, ek):
    sonuc = dict(taban)
    for k, v in (ek or {}).items():
        sonuc[k] = _birlestir(taban[k], v) if isinstance(v, dict) and isinstance(taban.get(k), dict) else v
    return sonuc


def ayar_yukle(yol=None, ornek=None):
    for aday in (yol or AYAR_DOSYASI, ornek or AYAR_ORNEGI):
        if os.path.isfile(aday):
            try:
                with open(aday, encoding="utf-8") as f:
                    veri = json.load(f)
                if isinstance(veri, dict):
                    return _birlestir(VARSAYILAN, {k: v for k, v in veri.items() if not k.startswith("_")})
            except (OSError, ValueError):
                break
    return json.loads(json.dumps(VARSAYILAN))


# ---------- veri okuma ----------

def _json_oku(yol):
    try:
        with open(yol, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def kanal_ozeti(kanal, veri_kok=None):
    return _json_oku(os.path.join(veri_kok or VERI_KOK, kanal, "ozet.json"))


def _zaman(s):
    try:
        t = datetime.fromisoformat(str(s))
        return t.replace(tzinfo=None) if t.tzinfo else t
    except (TypeError, ValueError):
        return None


def veri_yasi_saat(ozet, simdi):
    """Rapor kanalında dosya tarihlerinin en eskisi, API kanalında üretim zamanı. Bilinmiyorsa None."""
    tarihler = [_zaman(v) for v in (ozet.get("dosya_tarihleri") or {}).values()]
    tarihler = [t for t in tarihler if t]
    t = min(tarihler) if tarihler else _zaman(ozet.get("olusturma"))
    return None if t is None else max((simdi - t).total_seconds() / 3600, 0.0)


# ---------- kural motoru (saf kod: ağ yok, model yok) ----------

def _bulgu(anahtar, onem, baslik, ayrinti, ajan=None, prompt=None, kanal=None):
    return {"anahtar": anahtar, "onem": onem, "baslik": baslik, "ayrinti": ayrinti, "ajan": ajan,
            "prompt": prompt, "kanal": kanal}


def _kisa_hash(*parcalar):
    return hashlib.sha1("|".join(map(str, parcalar)).encode("utf-8")).hexdigest()[:10]


def _liste(l):
    l = [str(x) for x in l]
    return ", ".join(l[:MAKS_SKU_PROMPT]) + (f" (+{len(l) - MAKS_SKU_PROMPT} daha)" if len(l) > MAKS_SKU_PROMPT else "")


def kurallari_degerlendir(ayar, simdi, veri_kok=None):
    k = ayar["kurallar"]
    bulgular = []
    for kanal in KANALLAR:
        o = kanal_ozeti(kanal, veri_kok)
        if o is None:
            continue
        ajan = KANAL_AJAN[kanal]
        yol = f"../../veri/{kanal}/ozet.json"
        rapor = kanal in RAPOR_KANALLARI
        yas = veri_yasi_saat(o, simdi)
        esik = k["rapor_eski_saat"] if rapor else k["veri_eski_saat"]
        if yas is not None and yas > esik:
            bulgular.append(_bulgu(f"veri_eski:{kanal}", "orta", f"{kanal}: veri eski ({yas:.0f} saat)",
                                   ("Panelden güncel raporu indirip veri/ithal/ altına koy ve `python baglayicilar/ithal.py "
                                    f"{kanal}` çalıştır." if rapor else "Bağlayıcı çalışmadı ya da anahtar süresi dolmuş olabilir: "
                                    f"`python baglayicilar/{kanal}.py` ve .env anahtarlarını kontrol et."), kanal=kanal))
        # "dosya yok" = rapor henüz konmamış (kanal kurulmamış); hata değil, gürültü üretme
        hatalar = {a: m for a, m in (o.get("kaynak_hatalari") or {}).items() if not str(m).startswith("dosya yok")}
        if hatalar:
            bulgular.append(_bulgu(f"kaynak_hatasi:{kanal}:{_kisa_hash(sorted(hatalar))}", "yuksek",
                                   f"{kanal}: bağlayıcı hatası ({', '.join(hatalar)})",
                                   "; ".join(f"{a}: {str(m)[:150]}" for a, m in hatalar.items()), kanal=kanal))
        dusuk = o.get("dusuk_stok") or []
        if dusuk:
            skular = [d.get("sku") or d.get("baslik") for d in dusuk]
            bulgular.append(_bulgu(
                f"dusuk_stok:{kanal}:{_kisa_hash(sorted(map(str, skular)))}", "yuksek",
                f"{kanal}: {len(dusuk)} üründe stok düşük", _liste(skular), ajan=k["dusuk_stok_ajani"], kanal=kanal,
                prompt=(f"{kanal} kanalında stoğu eşiğin altına inen ürünler: {_liste(skular)}. Önce {yol} ve "
                        "../../veri/urunler.csv dosyalarını oku. Her ürün için: tahmini tükenme riski, tedarik/dolum "
                        "önceliği ve diğer kanallara stok dağıtımı için TASLAK eylem planı yaz. Rakamları dosyalardan al, "
                        "eksik veriyi (min_stok, maliyet) 'Eksik veri' olarak listele; tahmin yürütme.")))
        paket, iptal = o.get("siparis_paketi") or 0, o.get("iptal_orani")
        if isinstance(iptal, (int, float)) and paket >= k["iptal_min_paket"] and iptal > k["iptal_orani_esik"]:
            bulgular.append(_bulgu(
                f"iptal_orani:{kanal}:{simdi:%G-W%V}", "yuksek",
                f"{kanal}: iptal oranı %{iptal * 100:.1f} (eşik %{k['iptal_orani_esik'] * 100:.0f})",
                f"{paket} paketin {o.get('iptal_paket')} tanesi iptal.", ajan=ajan, kanal=kanal,
                prompt=(f"{kanal} kanalında iptal oranı %{iptal * 100:.1f} (eşik %{k['iptal_orani_esik'] * 100:.0f}, "
                        f"{paket} paket). {yol} içindeki en_cok_satanlar tablosunda SKU bazında iptal_adet'e bak. "
                        "Olası nedenleri (stok tutarsızlığı, fiyat/kargo, hazırlık süresi) veriye dayanarak sırala ve "
                        "kullanıcının uygulayacağı TASLAK düzeltme listesi yaz. Neden uydurma; veri yoksa 'doğrulanamadı' de.")))
        soru = o.get("bekleyen_soru")
        if isinstance(soru, int) and soru > 0:
            bulgular.append(_bulgu(
                f"bekleyen_soru:{kanal}:{simdi:%Y-%m-%d}", "orta", f"{kanal}: {soru} cevaplanmamış müşteri sorusu",
                "Cevap süresi mağaza puanını etkiler.", ajan="iletisim-destek", kanal=kanal,
                prompt=(f"{kanal} kanalında {soru} cevap bekleyen müşteri sorusu var. ../../veri/{kanal}/sorular.json dosyasını "
                        "oku ve her soru için kısa, nazik, markaya uygun CEVAP TASLAĞI yaz. Göndermeyeceksin; taslakları "
                        "kullanıcı panelden yapıştıracak. Müşteri kişisel verisi yazma.")))
        onaysiz = o.get("onaysiz_urun") or []
        if onaysiz:
            bulgular.append(_bulgu(
                f"onaysiz:{kanal}:{_kisa_hash(sorted(map(str, onaysiz)))}", "orta",
                f"{kanal}: {len(onaysiz)} ürün onaysız/reddedilmiş", _liste(onaysiz), ajan=ajan, kanal=kanal,
                prompt=(f"{kanal} kanalında onaylanmamış/reddedilmiş ürünler: {_liste(onaysiz)}. {yol} ve "
                        f"../../veri/{kanal}/urunler.json içindeki durum/ilk_hata/red_nedeni alanlarını oku; her ürün için "
                        "düzeltme TASLAĞI (başlık, görsel, kategori, öznitelik) yaz. Panelde değişiklik kullanıcıdadır.")))
    fin = _json_oku(os.path.join(veri_kok or VERI_KOK, "finans", "mutabakat.json"))
    if fin:
        eksik = fin.get("bankada_bulunamayan_hakedis") or []
        if eksik:
            bulgular.append(_bulgu(
                f"hakedis_eksik:{_kisa_hash(sorted((e['kanal'], e['odeme_tarihi'], e['beklenen']) for e in eksik))}", "yuksek",
                f"Finans: vadesi gelmiş {len(eksik)} hakediş bankada bulunamadı "
                f"({sum(e['beklenen'] for e in eksik):,.2f} TL)", "; ".join(
                    f"{e['kanal']} {e['odeme_tarihi']} {e['beklenen']:,.2f} TL" for e in eksik[:8]),
                ajan="finans-kontrol", kanal="finans",
                prompt=("Banka mutabakatında bankada bulunamayan hakedişler var. ../../veri/finans/ozet.json ve mutabakat.json'u "
                        "oku. Her kalem için olası nedenleri (parçalı/toplu yatış, komisyon mahsubu, tarih farkı) 'doğrulanamadı' "
                        "çerçevesinde sırala, kullanıcının pazaryerine yazacağı itiraz/sorgu TASLAĞI hazırla. IBAN yazma.")))
    fin_ozet = _json_oku(os.path.join(veri_kok or VERI_KOK, "finans", "hakedis.json")) or {}
    for kanal, h in fin_ozet.items():
        if h.get("kontrol"):
            bulgular.append(_bulgu(
                f"kesinti_tutarsiz:{kanal}:{_kisa_hash([c.get('siparis_no') for c in h['kontrol']])}", "orta",
                f"Finans/{kanal}: {len(h['kontrol'])} satırda brüt-kesinti-net tutmuyor",
                "Olası hatalı kesinti; itiraz adayı.", ajan="finans-kontrol", kanal="finans",
                prompt=(f"{kanal} hakediş raporunda brüt-komisyon-kargo-hizmet=net tutmayan satırlar var. "
                        "../../veri/finans/hakedis.json içindeki kontrol alanını oku ve itiraz adayı satırlar için "
                        "TASLAK itiraz listesi yaz. Rakamları dosyadan al.")))
    analiz = _json_oku(os.path.join(veri_kok or VERI_KOK, "analiz", "ozet.json"))
    if analiz:
        bulgular.extend(_analiz_bulgulari(analiz, veri_kok))
    denetim = _json_oku(os.path.join(veri_kok or VERI_KOK, "nidazeytin", "denetim.json"))
    if denetim:
        bulgular.extend(_denetim_bulgulari(denetim))
    for t in ayar.get("takvim") or []:
        try:
            gun = date.fromisoformat(t["tarih"])
            hazir = int(t.get("hazirlik_gun", 21))
        except (KeyError, ValueError, TypeError):
            continue
        kalan = (gun - simdi.date()).days
        if 0 <= kalan <= hazir:
            bulgular.append(_bulgu(
                f"takvim:{t.get('ad')}:{t['tarih']}", "orta", f"Takvim: {t.get('ad')} {kalan} gün sonra ({t['tarih']})",
                f"Hazırlık penceresi {hazir} gün.", ajan=t.get("ajan"), prompt=t.get("prompt"), kanal="takvim"))
    bulgular.sort(key=lambda b: (ONEM_SIRASI.get(b["onem"], 9), b["anahtar"]))
    return bulgular


def _denetim_bulgulari(d):
    """veri/nidazeytin/denetim.json (site_denetim.py, kodla): güvenlik/yapısal veri -> kullanıcı; kırık bağlantı ve SEO -> web-seo taslağı."""
    out, b = [], {x["kod"]: x for x in d.get("bulgular", [])}
    guv = [b[k] for k in ("gecersiz_jsonld", "supheli_icerik") if k in b]
    if guv:
        sayfalar = sorted({u for x in guv for u in x["ornekler"]})
        out.append(_bulgu(
            f"site_guvenlik:{_kisa_hash(sayfalar)}", "yuksek", f"Site: {len(sayfalar)} sayfada geçersiz yapısal veri / şüpheli kullanıcı içeriği",
            _liste(sayfalar) + ". Genelde yorum yazar adındaki enjeksiyon denemesi izi: yönetim panelinden yorumu sil, platform sağlayıcısından alan temizliğini iste.",
            kanal="site"))
    if "kirik_baglanti" in b:
        k = d.get("kirik_baglantilar") or []
        satir = [f"{x['hedef'].replace('https://www.nidazeytin.com', '')} (HTTP {x['durum']})" for x in k]
        out.append(_bulgu(
            f"site_kirik:{_kisa_hash(sorted(x['hedef'] for x in k))}", "yuksek", f"Site: {len(k)} kırık iç bağlantı", _liste(satir),
            ajan="web-seo", kanal="site",
            prompt=("Site denetiminde kırık bağlantılar bulundu: " + _liste(satir) + ". ../../veri/nidazeytin/denetim.json içindeki kirik_baglantilar "
                    "alanını oku (hangi sayfalardan verildiği var). Her biri için düzeltme TASLAĞI yaz: doğru adres, 301 yönlendirme önerisi ya da bağlantıyı "
                    "kaldırma. Sitede değişiklik kullanıcıdadır; adres uydurma.")))
    orta = [x for x in d.get("bulgular", []) if x["onem"] == "orta"]
    if orta:
        ozet = ", ".join(f"{x['kod']} ({x['sayfa']})" for x in orta)
        out.append(_bulgu(
            f"site_seo:{_kisa_hash(sorted((x['kod'], x['sayfa']) for x in orta))}", "orta", f"Site SEO: {len(orta)} türde orta öncelikli sorun", ozet,
            ajan="web-seo", kanal="site",
            prompt=("nidazeytin.com teknik SEO denetimi sonuçları (kodla üretildi): " + ozet + ". ../../veri/nidazeytin/denetim.json ve "
                    "../../cikti/site_denetim/ altındaki son raporu oku. Öncelik: yinelenen başlık/açıklama (ürün varyant sayfalarını ayırt eden başlık ve "
                    "açıklama TASLAKLARI), kategori/sayfalarda H1 eksikliği, çoklu H1. Başlıkları rehberdeki formülle yaz; sitede değişiklik kullanıcıdadır; "
                    "rakamları rapordan al, uydurma.")))
    return out


def _analiz_bulgulari(analiz, veri_kok):
    """veri/analiz/ozet.json (analiz.py, kodla) -> bulgular: zararına satış, stok tutarsızlığı, listeleme, kapsam, eksik veri."""
    out = []
    zarar = {}
    for s in analiz.get("zarar_edenler") or []:
        zarar.setdefault(s["kanal"], []).append(s)
    for kanal, liste in zarar.items():
        skular = [f"{s['sku']} (net {s['net_marj_tl']} TL, hedef fiyat {s.get('hedef_fiyat')})" for s in liste]
        out.append(_bulgu(
            f"zarar:{kanal}:{_kisa_hash(sorted(s['sku'] for s in liste))}", "yuksek",
            f"{kanal}: {len(liste)} üründe zararına satış", _liste(skular), ajan=KANAL_AJAN.get(kanal), kanal=kanal,
            prompt=(f"{kanal} kanalında net marjı negatif ürünler var. ../../veri/analiz/ozet.json ve marj.json'u oku "
                    f"(rakamlar kodla hesaplanmıştır, kendin hesaplama): {_liste(skular)}. Her ürün için: fiyatı hedef fiyata "
                    "çekme, kampanya/kupon kurgusunu gözden geçirme, paket (Tanışma Paketi gibi) ile sepet büyütme ve kanaldan "
                    "çekilme seçeneklerini kâr etkisiyle TASLAK olarak karşılaştır. Fiyatı değiştirmezsin; karar kullanıcıda. "
                    "Eksik veri varsa listele, tahmin yürütme.")))
    kritik = [b for b in (analiz.get("stok_bulgulari") or []) if b.get("onem") == "yuksek"]
    if kritik:
        out.append(_bulgu(
            f"stok_tutarsiz:{_kisa_hash(sorted((b['sku'], b['kanal']) for b in kritik))}", "yuksek",
            f"Stok: {len(kritik)} üründe kanal stoğu ana stoktan fazla (stoksuz satış riski)",
            _liste([f"{b['sku']}@{b['kanal']} ({b['kanal_stok']}>{b['ana_stok']})" for b in kritik]),
            ajan="tedarik-stok", kanal="stok",
            prompt=("Kanal stokları ana stoktan fazla gösteriyor. ../../veri/analiz/stok_senkron.json ve ../../veri/urunler.csv'yi oku. "
                    "Her SKU için stoğun kanallara nasıl dağıtılacağına dair TASLAK senkron planı yaz (kullanıcı panelden uygular). "
                    "Rakamları dosyadan al.")))
    lis = _json_oku(os.path.join(veri_kok or VERI_KOK, "analiz", "listeleme.json")) or {}
    kanal_sorun = {}
    for s in lis.get("sorunlar") or []:
        yeni = [x for x in s["sorunlar"] if x not in ("onaysiz", "satista_degil")]   # onaysızlar ayrı kuralda
        if yeni:
            kanal_sorun.setdefault(s["kanal"], []).append(f"{s['sku']}: {','.join(yeni)}")
    for kanal, liste in kanal_sorun.items():
        out.append(_bulgu(
            f"listeleme:{kanal}:{_kisa_hash(sorted(liste))}", "dusuk", f"{kanal}: {len(liste)} listelemede başlık/içerik eksiği",
            _liste(liste), ajan=KANAL_AJAN.get(kanal), kanal=kanal,
            prompt=(f"{kanal} kanalında başlık sorunları: {_liste(liste)}. ../../veri/analiz/listeleme.json ve kendi rehberindeki "
                    "başlık formülünü kullanarak her ürün için düzeltilmiş BAŞLIK ve açıklama TASLAĞI yaz. Panelde değişiklik "
                    "kullanıcıdadır; anahtar kelimeleri uydurma, rehberdekileri kullan.")))
    bosluk = {}
    for s in lis.get("kapsam_bosluk") or []:
        for k in s["eksik_kanallar"]:
            bosluk.setdefault(k, []).append(s["sku"])
    for kanal, skular in bosluk.items():
        out.append(_bulgu(
            f"kapsam:{kanal}:{_kisa_hash(sorted(skular))}", "dusuk", f"{kanal}: {len(skular)} ürün bu kanalda listelenmemiş",
            _liste(skular), ajan=KANAL_AJAN.get(kanal), kanal=kanal,
            prompt=(f"Şu ürünler diğer kanallarda satışta ama {kanal} kanalında yok: {_liste(skular)}. "
                    "../../veri/urunler.csv'den ürün bilgilerini oku ve kanal için LİSTELEME TASLAĞI (başlık, açıklama, "
                    "öznitelikler) hazırla. Maliyeti boş ürünlerde fiyat önerme; yayın kullanıcıdadır.")))
    fark = analiz.get("fiyat_farki_buyuk") or []  # noqa: E501
    if fark:
        satirlar = [f"{x['sku']}: " + ", ".join(f"{k} {v:g}" for k, v in x["fiyatlar"].items()) for x in fark]
        out.append(_bulgu(
            f"fiyat_farki:{_kisa_hash(sorted(x['sku'] for x in fark))}", "orta",
            f"Fiyat: {analiz.get('fiyat_farki_sayisi', len(fark))} üründe kanallar arası fark %{analiz.get('fiyat_fark_esigi', 0.15) * 100:.0f} üstünde",
            _liste(satirlar), ajan="pazaryeri-butik", kanal="fiyat",
            prompt=("Aynı ürünün kanallar arası satış fiyatı farklı: " + _liste(satirlar) + ". ../../veri/analiz/fiyat_karsilastirma.json ve "
                    "marj.json'u oku (rakamlar kodla hesaplanmıştır). Pazaryeri komisyonu ve kargo farkını da hesaba katarak hangi farkın "
                    "doğal, hangisinin kanal çatışması ya da marj riski olduğunu 'doğrulanamadı' çerçevesinde sırala; fiyat hizalama "
                    "TASLAĞI yaz. Fiyatı değiştirmezsin; karar kullanıcıda.")))
    ev = analiz.get("eksik_veri") or {}
    parcalar = []
    if ev.get("komisyon_bilinmeyen_kanallar"):
        parcalar.append("komisyon oranı: " + ", ".join(ev["komisyon_bilinmeyen_kanallar"]))
    if ev.get("kargo_tarifesi_eksik_kanallar"):
        parcalar.append("kargo tarifesi: " + ", ".join(ev["kargo_tarifesi_eksik_kanallar"]))
    if ev.get("maliyet_ya_da_kdv_eksik_sku"):
        parcalar.append(f"maliyet/KDV (urunler.csv): {len(ev['maliyet_ya_da_kdv_eksik_sku'])} SKU")
    if ev.get("ana_stok_bos_sku"):
        parcalar.append(f"ana stok (urunler.csv): {len(ev['ana_stok_bos_sku'])} SKU")
    if parcalar:
        out.append(_bulgu(f"eksik_veri:{_kisa_hash(parcalar)}", "orta", "Marj/stok analizi için eksik veri",
                          "; ".join(parcalar) + ". veri/analiz.json ve veri/urunler.csv doldurulmalı.", kanal="analiz"))
    return out


def gunluk_ozet_uret(ayar, simdi, bulgular, veri_kok=None, oneri_sayim=None):
    """Günlük özet: tamamen kodla, model yok. Markdown."""
    s = [f"# Günlük özet — {simdi:%d.%m.%Y %H:%M}", "",
         "_Kodla üretildi (model çağrılmadı). Rakamlar bağlayıcı çıktılarındandır._", ""]
    s += ["## Kanallar", "", "| Kanal | Veri yaşı | Paket | Geçerli ciro (TL) | İptal | Düşük stok | Bekleyen soru |", "|---|---|---|---|---|---|---|"]
    var = False
    for kanal in KANALLAR:
        o = kanal_ozeti(kanal, veri_kok)
        if o is None:
            continue
        var = True
        yas = veri_yasi_saat(o, simdi)
        iptal = o.get("iptal_orani")
        para = " ⚠ TL değil/doğrulanmadı" if (o.get("para_birimi_dogrulanmadi") or "para biriminde" in o.get("not", "")) else ""
        s.append(f"| {kanal} | {'?' if yas is None else f'{yas:.0f} sa'} | {o.get('siparis_paketi', '-')} | "
                 f"{o.get('gecerli_ciro_tl', '-')}{para} | {'-' if iptal is None else f'%{iptal * 100:.1f}'} | "
                 f"{len(o.get('dusuk_stok') or [])} | {'-' if o.get('bekleyen_soru') is None else o['bekleyen_soru']} |")
    if not var:
        s += ["| _veri yok_ | | | | | | |"]
    fin = _json_oku(os.path.join(veri_kok or VERI_KOK, "finans", "ozet.json"))
    if fin and fin.get("mutabakat_ozeti"):
        m = fin["mutabakat_ozeti"]
        s += ["", "## Finans", "",
              f"- Vadesi gelen hakediş: {m.get('toplam_beklenen_vadesi_gelen', 0):,.2f} TL; bankada eşleşen: "
              f"{m.get('toplam_eslesen', 0):,.2f} TL; bulunamayan: {m.get('toplam_bulunamayan', 0):,.2f} TL; "
              f"bankada kaynağı bilinmeyen giriş: {m.get('bankada_eslesmeyen_giris_sayisi', 0)}"]
    s += ["", "## Dikkat gerektirenler", ""]
    if bulgular:
        for b in bulgular:
            ek = f" → ajan: `{b['ajan']}`" if b["ajan"] else ""
            s.append(f"- **[{b['onem']}] {b['baslik']}**{ek}: {b['ayrinti']}")
    else:
        s.append("- Kural eşiklerini aşan bir şey yok.")
    if oneri_sayim is not None:
        s += ["", "## Karar defteri", "",
              f"- Karar bekleyen öneri: **{oneri_sayim.get('bekliyor', 0)}** · onaylanıp uygulanmayı bekleyen: "
              f"{oneri_sayim.get('onaylandi', 0)} · uygulanmış, ölçülmeyi bekleyen: {oneri_sayim.get('uygulandi', 0)} · "
              f"ölçülmüş: {oneri_sayim.get('olculdu', 0)}",
              "- Karar vermek için ofiste `/kararlar.html` sayfasını aç."]
    s += ["", "## Karar sende", "",
          "Aşağıdaki işleri ajanlara vermek için ofiste ilgili ajana görev ver ya da `zamanlama.json` içinde "
          "`model_gorevleri.etkin` seçeneğini aç. Ajanlar yalnız taslak üretir; yayın, fiyat, mail ve ödeme sende."]
    return "\n".join(s) + "\n"


# ---------- zamanlayıcı ----------

def _varsayilan_calistir(komut, zaman_asimi):
    try:
        s = subprocess.run(komut, cwd=KOK, capture_output=True, text=True, timeout=zaman_asimi)
        return s.returncode, (s.stdout + s.stderr)[-400:]
    except (subprocess.TimeoutExpired, OSError) as e:
        return -1, type(e).__name__


class Zamanlayici:
    def __init__(self, ayar_fn=ayar_yukle, gorev_baslat=None, olay_yaz=ortak.olay_yaz, calistir=_varsayilan_calistir,
                 simdi_fn=datetime.now, veri_kok=None, durum_dosyasi=None, gunluk_dizin=None, ortam=None,
                 oneri_dizin=None, aylik_dizin=None, katalog=None, hafizaya=True, yedek_fn=None):
        self.ayar_fn, self.gorev_baslat, self.olay_yaz = ayar_fn, gorev_baslat, olay_yaz
        self.calistir, self.simdi_fn = calistir, simdi_fn
        self.veri_kok = veri_kok or VERI_KOK
        self.durum_dosyasi = durum_dosyasi or DURUM_DOSYASI
        self.gunluk_dizin = gunluk_dizin or GUNLUK_DIZIN
        self.ortam = ortam if ortam is not None else os.environ
        self.oneri_dizin, self.katalog, self.hafizaya = oneri_dizin, katalog, hafizaya
        self.yedek_fn = yedek_fn        # None: otomatik yedek kapalı (sunucu yedek.olustur'u verir)
        self.aylik_dizin = aylik_dizin or os.path.join(ortak.CIKTI_DIZINI, "aylik")
        self._durdur = threading.Event()
        self._kilit = threading.Lock()

    # durum
    def durum_oku(self):
        d = _json_oku(self.durum_dosyasi) or {}
        d.setdefault("yapilan", {}), d.setdefault("tetik", {}), d.setdefault("model_sayac", {}), d.setdefault("son_bulgular", [])
        return d

    def durum_yaz(self, d):
        os.makedirs(os.path.dirname(self.durum_dosyasi), exist_ok=True)
        gecici = self.durum_dosyasi + ".tmp"
        with open(gecici, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=1)
        os.replace(gecici, self.durum_dosyasi)

    # çekim
    def cekim_komutlari(self, ayar):
        py, kapali = sys.executable, set(ayar["cekim"].get("kapali_kanallar") or [])
        komutlar = []
        for kanal, anahtarlar in API_KANALLARI.items():
            if kanal not in kapali and all(str(self.ortam.get(a, "")).strip() for a in anahtarlar):
                komutlar.append((kanal, [py, os.path.join(KOK, "baglayicilar", f"{kanal}.py")]))
        for kanal, (anahtarlar, dosya) in SOSYAL_KANALLARI.items():
            if kanal not in kapali and all(str(self.ortam.get(a, "")).strip() for a in anahtarlar):
                komutlar.append((kanal, [py, os.path.join(KOK, "baglayicilar", dosya)]))
        if "nidazeytin" not in kapali:   # kendi sitenin herkese açık ürün XML'i: anahtar gerekmez
            komutlar.append(("nidazeytin", [py, os.path.join(KOK, "baglayicilar", "site_xml.py")]))
        ithal_kok = os.path.join(self.veri_kok, "ithal")
        for kanal in RAPOR_KANALLARI:
            if kanal not in kapali and self._girdi_yeni_mi(os.path.join(ithal_kok, kanal),
                                                          os.path.join(self.veri_kok, kanal, "ozet.json")):
                komutlar.append((kanal, [py, os.path.join(KOK, "baglayicilar", "ithal.py"), kanal]))
        fin_girdiler = [os.path.join(ithal_kok, k) for k in (*KANALLAR, "banka")]
        if "finans" not in kapali and any(self._girdi_yeni_mi(d, os.path.join(self.veri_kok, "finans", "ozet.json"),
                                                               ("hakedis", "ekstre")) for d in fin_girdiler):
            komutlar.append(("finans", [py, os.path.join(KOK, "baglayicilar", "finans.py")]))
        # analiz (marj/stok/listeleme) en sona: kodla, ağsız; katalog ve en az bir kanal verisi varsa her çekimde yenilenir
        if "analiz" not in kapali and os.path.isfile(os.path.join(self.veri_kok, "urunler.csv")) and any(
                os.path.isfile(os.path.join(self.veri_kok, k, "urunler.json")) for k in KANALLAR):
            komutlar.append(("analiz", [py, os.path.join(KOK, "baglayicilar", "analiz.py")]))
        return komutlar

    @staticmethod
    def _girdi_yeni_mi(girdi_dizin, cikti_dosya, onekler=("siparisler", "urunler")):
        if not os.path.isdir(girdi_dizin):
            return False
        mt = [os.path.getmtime(os.path.join(girdi_dizin, f)) for f in os.listdir(girdi_dizin)
              if f.lower().endswith((".csv", ".xlsx")) and f.split(".")[0] in onekler]
        if not mt:
            return False
        return not os.path.isfile(cikti_dosya) or max(mt) > os.path.getmtime(cikti_dosya)

    def cekim_yap(self, ayar):
        sonuclar = {}
        for kanal, komut in self.cekim_komutlari(ayar):
            kod, cikti = self.calistir(komut, CEKIM_ZAMAN_ASIMI)
            sonuclar[kanal] = "tamam" if kod == 0 else f"hata({kod})"
            if kod != 0:
                self.olay_yaz({"tur": "zamanlayici", "alt": "cekim_hatasi", "kanal": kanal, "detay": cikti[-200:]})
        return sonuclar

    # tetik
    def tetikle(self, bulgular, ayar, d, simdi):
        mg = ayar["model_gorevleri"]
        bekleme = timedelta(hours=mg["ayni_konu_bekleme_saat"])
        bugun = simdi.strftime("%Y-%m-%d")
        sonuc = {"gorev": [], "oneri": [], "bekletilen": []}
        adaylar = []
        for b in bulgular:
            son = _zaman(d["tetik"].get(b["anahtar"]))
            if not (son and simdi - son < bekleme):       # aynı konu yakın zamanda bildirilmediyse aday
                adaylar.append((son is not None, ONEM_SIRASI.get(b["onem"], 9), b["anahtar"], b))
        # Adalet: hiç tetiklenmemiş konular önce (günlük sınır varken tekrar eden alarm yenilerini aç bırakmasın)
        for _, _, _, b in sorted(adaylar, key=lambda x: x[:3]):
            if b["ajan"] and mg["etkin"] and b["prompt"]:
                if d["model_sayac"].get(bugun, 0) >= mg["gunluk_ust_sinir"]:
                    sonuc["bekletilen"].append(b["anahtar"])
                    continue
                try:
                    self.gorev_baslat(b["ajan"], prompt=b["prompt"][:ortak.MAKS_GIRDI], kaynak="otomatik")
                except Exception as e:                    # ajan meşgul/kurulu değil: işaretleme, sonraki tikte dene
                    sonuc["bekletilen"].append(b["anahtar"])
                    self.olay_yaz({"tur": "zamanlayici", "alt": "gorev_baslatilamadi", "anahtar": b["anahtar"],
                                   "ajan": b["ajan"], "detay": str(e)[:150]})
                    continue
                d["model_sayac"][bugun] = d["model_sayac"].get(bugun, 0) + 1
                d["tetik"][b["anahtar"]] = simdi.isoformat(timespec="seconds")
                sonuc["gorev"].append(b["anahtar"])
                self.olay_yaz({"tur": "zamanlayici", "alt": "gorev", "anahtar": b["anahtar"], "ajan": b["ajan"],
                               "baslik": b["baslik"]})
            else:
                d["tetik"][b["anahtar"]] = simdi.isoformat(timespec="seconds")
                sonuc["oneri"].append(b["anahtar"])
                self.olay_yaz({"tur": "zamanlayici", "alt": "oneri" if b["ajan"] else "bulgu", "anahtar": b["anahtar"],
                               "ajan": b["ajan"], "onem": b["onem"], "baslik": b["baslik"]})
        d["model_sayac"] = {g: n for g, n in d["model_sayac"].items() if g >= (simdi - timedelta(days=7)).strftime("%Y-%m-%d")}
        return sonuc

    def karar_defteri_isleri(self, simdi, d):
        """Kodla: sipariş defterini güncelle, vadesi gelen öneri ölçümlerini yap (ajan hafızasına yazar), ayın özetini üret."""
        sonuc = {}
        try:
            sonuc["defter"] = oneriler.defter_guncelle(dizin=self.oneri_dizin, veri_kok=self.veri_kok, katalog=self.katalog)
            sonuc["olculen"] = oneriler.olcum_calistir(simdi, self.oneri_dizin, self.veri_kok, hafizaya=self.hafizaya)
            for oid in sonuc["olculen"]:
                self.olay_yaz({"tur": "zamanlayici", "alt": "olcum", "oneri": oid})
            sonuc["gonderi_olculen"] = kuyruk.performans_olc(simdi, self.oneri_dizin, self.veri_kok, hafizaya=self.hafizaya)
            for gid in sonuc["gonderi_olculen"]:
                self.olay_yaz({"tur": "zamanlayici", "alt": "gonderi_olcum", "gonderi": gid})
            onceki_ay = (simdi.replace(day=1) - timedelta(days=1)).strftime("%Y-%m")
            if d.get("aylik_yapilan") != onceki_ay and oneriler.defter_oku(self.oneri_dizin)["siparisler"]:
                os.makedirs(self.aylik_dizin, exist_ok=True)
                yol = os.path.join(self.aylik_dizin, f"{onceki_ay}.md")
                with open(yol, "w", encoding="utf-8") as f:
                    f.write(oneriler.aylik_ozet(onceki_ay, self.oneri_dizin, self.veri_kok))
                d["aylik_yapilan"] = onceki_ay        # durumu tik() yazar (bayat üzerine yazmayı önler)
                sonuc["aylik"] = os.path.relpath(yol, KOK)
                self.olay_yaz({"tur": "zamanlayici", "alt": "aylik_ozet", "dosya": sonuc["aylik"]})
        except Exception as e:           # karar defteri hatası çekim/özet akışını durdurmasın
            sonuc["hata"] = f"{type(e).__name__}: {str(e)[:120]}"
            self.olay_yaz({"tur": "zamanlayici", "alt": "hata", "detay": sonuc["hata"]})
        return sonuc

    def ozet_yaz(self, ayar, simdi, bulgular):
        os.makedirs(self.gunluk_dizin, exist_ok=True)
        yol = os.path.join(self.gunluk_dizin, f"{simdi:%Y-%m-%d}.md")
        with open(yol, "w", encoding="utf-8") as f:
            f.write(gunluk_ozet_uret(ayar, simdi, bulgular, self.veri_kok,
                                     oneriler.ozet_satirlari(self.oneri_dizin)))
        self.olay_yaz({"tur": "zamanlayici", "alt": "gunluk_ozet", "dosya": os.path.relpath(yol, KOK),
                       "bulgu": len(bulgular)})
        return yol

    # döngü
    def tik(self):
        """Bir kontrol turu: zamanı gelmiş işleri yapar. Hiçbir iş yoksa yalnız saat karşılaştırır (0 maliyet)."""
        with self._kilit:
            ayar, simdi = self.ayar_fn(), self.simdi_fn()
            if not ayar.get("etkin"):
                return {"etkin": False}
            d = self.durum_oku()
            hm, bugun = simdi.strftime("%H:%M"), simdi.strftime("%Y-%m-%d")
            yapilan = d["yapilan"].setdefault(bugun, [])
            d["yapilan"] = {bugun: yapilan}               # yalnız bugünü tut
            rapor = {}
            bekleyen = [s for s in ayar["cekim"]["saatler"] if s <= hm and f"cekim:{s}" not in yapilan]
            if bekleyen:
                rapor["cekim"] = self.cekim_yap(ayar)
                rapor["defter"] = self.karar_defteri_isleri(simdi, d)
                bulgular = kurallari_degerlendir(ayar, simdi, self.veri_kok)
                rapor["tetik"] = self.tetikle(bulgular, ayar, d, simdi)
                d["son_bulgular"] = [{k: b[k] for k in ("anahtar", "onem", "baslik", "ajan", "kanal")} for b in bulgular]
                yapilan.extend(f"cekim:{s}" for s in bekleyen)
            saat = ayar["sabah_ozeti"].get("saat")
            if saat and saat <= hm and "ozet" not in yapilan:
                bulgular = kurallari_degerlendir(ayar, simdi, self.veri_kok)
                rapor["ozet"] = os.path.relpath(self.ozet_yaz(ayar, simdi, bulgular), KOK)
                yapilan.append("ozet")
            if self.yedek_fn and d.get("yedek_gun") != bugun:      # günde en çok bir kez, kodla, ağsız
                try:
                    yol = self.yedek_fn(simdi=simdi)
                    d["yedek_gun"] = bugun
                    rapor["yedek"] = os.path.basename(yol) if yol else "yedeklenecek dosya yok"
                    self.olay_yaz({"tur": "zamanlayici", "alt": "yedek", "dosya": rapor["yedek"]})
                except Exception as e:                            # yedek hatası çekim/özet akışını durdurmasın
                    rapor["yedek"] = f"hata: {type(e).__name__}"
                    self.olay_yaz({"tur": "zamanlayici", "alt": "hata", "detay": f"yedek: {type(e).__name__}: {str(e)[:100]}"})
            if rapor:
                d["son_tik"] = simdi.isoformat(timespec="seconds")
                self.durum_yaz(d)
            return rapor

    def calis(self):
        while not self._durdur.is_set():
            try:
                self.tik()
            except Exception as e:  # zamanlayıcı sunucuyu asla düşürmesin
                try:
                    self.olay_yaz({"tur": "zamanlayici", "alt": "hata", "detay": f"{type(e).__name__}: {str(e)[:150]}"})
                except Exception:
                    pass
            self._durdur.wait(max(int(self.ayar_fn().get("kontrol_aralik_sn", 60)), 10))

    def baslat(self):
        t = threading.Thread(target=self.calis, name="zamanlayici", daemon=True)
        t.start()
        return t

    def durdur(self):
        self._durdur.set()


def durum_yaniti(ayar=None):
    ayar = ayar or ayar_yukle()
    d = _json_oku(DURUM_DOSYASI) or {}
    return {"etkin": bool(ayar.get("etkin")), "model_gorevleri_etkin": bool(ayar["model_gorevleri"]["etkin"]),
            "cekim_saatleri": ayar["cekim"]["saatler"], "ozet_saati": ayar["sabah_ozeti"].get("saat"),
            "son_tik": d.get("son_tik"), "son_bulgular": d.get("son_bulgular", []),
            "bugun_model_gorevi": (d.get("model_sayac") or {}).get(datetime.now().strftime("%Y-%m-%d"), 0)}


def main():
    ap = argparse.ArgumentParser(description="Zamanlayıcı / kural motoru (elle çalıştırma)")
    ap.add_argument("--kuru", action="store_true", help="yalnız mevcut veriye kuralları uygula ve bulguları yaz (hiçbir şey çalıştırmaz)")
    ap.add_argument("--simdi", action="store_true", help="çekimi + kuralları + günlük özeti şimdi çalıştır (model görevi başlatmaz)")
    a = ap.parse_args()
    ayar = ayar_yukle()
    simdi = datetime.now()
    if a.kuru or not a.simdi:
        for b in kurallari_degerlendir(ayar, simdi):
            print(f"[{b['onem']}] {b['baslik']}" + (f"  -> ajan: {b['ajan']}" if b["ajan"] else "") + f"\n    {b['ayrinti']}")
        return
    z = Zamanlayici(ayar_fn=lambda: {**ayar, "etkin": True, "model_gorevleri": {**ayar["model_gorevleri"], "etkin": False}},
                    olay_yaz=lambda o: None)
    sonuc = z.cekim_yap(ayar)
    bulgular = kurallari_degerlendir(ayar, simdi)
    print("çekim:", sonuc or "çalıştırılacak kanal yok (anahtar/rapor yok)")
    print("özet:", os.path.relpath(z.ozet_yaz(ayar, simdi, bulgular), KOK), f"({len(bulgular)} bulgu)")


if __name__ == "__main__":
    main()
