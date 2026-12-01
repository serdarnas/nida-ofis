#!/usr/bin/env python3
"""Finans bağlayıcısı: pazaryeri hakediş raporları + banka ekstresi -> mutabakat (yalnız stdlib, ağ yok).

Neden dosya: hakediş/ödeme uçları kanaldan kanala değişir ve çoğu doğrulanamadı; banka verisi için API zaten
istenmez. Her pazaryeri panelinde "hakediş / ödeme / cari hesap" raporu indirilebilir; banka ekstresi de CSV/XLSX
indirilir. Bu bağlayıcı ikisini okur, hakedişi kodla özetler ve bankada karşılığını arar. Model hesap YAPMAZ.

Girdi (hepsi `veri/ithal/` altında, git'e girmez):
  veri/ithal/<kanal>/hakedis.csv|xlsx      kanal: trendyol hepsiburada n11 pazarama pttavm akilliesnaf amazon ozon temu
  veri/ithal/banka/ekstre.csv|xlsx         Garanti BBVA vb. hesap hareketleri

Kullanım:
  python baglayicilar/finans.py                  # veri/finans/{hakedis,mutabakat,ozet}.json
  python baglayicilar/finans.py --sema           # yalnız sütun BAŞLIKLARI ve eşleşme (değer yok)
  python baglayicilar/finans.py --tolerans 1.0 --pencere 7   # TL farkı ve gün penceresi
Sütun adları uymazsa kodu değiştirme: `veri/ithal/<kanal>.eslesme.json` içine "hakedis" bölümü, banka için
`veri/ithal/banka.eslesme.json` içine "banka" bölümü yaz (bkz. ithal.py). Kanal anahtar kelimeleri
(`veri/ithal/finans.eslesme.json` -> {"anahtar_kelimeler": {"trendyol": ["..."]}}) yalnız YUMUŞAK ipucudur.

Gizlilik: hesap sahibi, IBAN, karşı taraf hesap no sütunları eşlenmez/okunmaz; açıklamalarda IBAN ve 10+ haneli
sayılar `***` ile maskelenir. Ajan çıktısına IBAN yazılmaz.
Sınır: bu bir KONTROL aracıdır; ödeme yapmaz, itiraz açmaz. Fark bulursa rapor eder, karar kullanıcıdadır.
"""
import argparse
import os
import re
import sys
from datetime import date, datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from baglayicilar import ithal, temel  # noqa: E402
from baglayicilar.temel import BaglayiciHatasi  # noqa: E402
import ortak  # noqa: E402

KANALLAR = ("trendyol", "hepsiburada", "n11", "pazarama", "pttavm", "akilliesnaf", "amazon", "ozon", "temu")
CIKTI_DIZINI = os.path.join(ortak.KOK, "veri", "finans")
VARSAYILAN_TOLERANS = 0.5   # TL
VARSAYILAN_PENCERE = 5      # gün
GORUNUR_BANKA_SATIRI = 30

HAKEDIS_ALANLARI = {
    "siparis_no": ["siparis no", "siparis numarasi", "siparis kodu", "order number", "order id", "order no"],
    "islem": ["islem tipi", "islem turu", "tur", "hareket tipi", "transaction type", "type"],
    "tarih": ["islem tarihi", "siparis tarihi", "tarih", "date"],
    "odeme_tarihi": ["odeme tarihi", "hakedis tarihi", "vade tarihi", "odenecek tarih", "payout date", "settlement date"],
    "brut": ["brut tutar", "satis tutari", "satis bedeli", "toplam satis", "tutar", "gross amount", "sales amount"],
    "komisyon": ["komisyon tutari", "komisyon bedeli", "komisyon", "commission", "referral fee"],
    "kargo": ["kargo tutari", "kargo bedeli", "kargo kesintisi", "kargo", "shipping fee"],
    "hizmet": ["hizmet bedeli", "platform hizmet bedeli", "hizmet kesintisi", "service fee", "fba fee"],
    "net": ["net hakedis", "hakedis tutari", "hakedis", "odenecek tutar", "net tutar", "net", "payout", "net amount"],
    "durum": ["odeme durumu", "durum", "status"],
}
HAKEDIS_ZORUNLU = ["net"]
BANKA_ALANLARI = {
    "tarih": ["islem tarihi", "tarih", "valor", "date"],
    "aciklama": ["aciklama", "islem aciklamasi", "detay", "description"],
    "tutar": ["tutar", "islem tutari", "miktar", "amount"],
    "alacak": ["alacak", "gelen", "credit"],
}
BANKA_ZORUNLU = ["tarih"]

ANAHTAR_KELIMELER = {   # yumuşak ipucu; unvanlar değişebilir, tutar+tarih asıl ölçüt
    "trendyol": ["trendyol", "dsm grup"], "hepsiburada": ["hepsiburada", "d-market", "d market"],
    "n11": ["n11", "dogan e ticaret", "dogan e-ticaret"], "pazarama": ["pazarama"],
    "pttavm": ["pttavm", "ptt"], "akilliesnaf": ["akilli esnaf", "ptt"], "amazon": ["amazon"],
    "ozon": ["ozon"], "temu": ["temu"],
}
_IBAN = re.compile(r"\bTR\s?\d{2}(?:\s?\w{4}){5}\s?\w{0,2}\b", re.I)
_UZUN_SAYI = re.compile(r"\d{10,}")


def maskele(metin):
    return _UZUN_SAYI.sub("***", _IBAN.sub("***", str(metin or "")))[:120]


def tarih_coz(x):
    if isinstance(x, datetime):
        return x.date()
    if isinstance(x, date):
        return x
    s = str(x or "").strip()
    if re.fullmatch(r"\d{5}(\.\d+)?", s):                      # Excel seri tarihi
        return date(1899, 12, 30) + timedelta(days=int(float(s)))
    for bicim in ("%d.%m.%Y", "%d.%m.%Y %H:%M:%S", "%d.%m.%Y %H:%M", "%Y-%m-%d", "%Y-%m-%d %H:%M:%S",
                  "%Y-%m-%dT%H:%M:%S", "%d/%m/%Y", "%d/%m/%Y %H:%M", "%d-%m-%Y"):
        try:
            return datetime.strptime(s, bicim).date()
        except ValueError:
            continue
    m = re.match(r"(\d{4}-\d{2}-\d{2})", s)
    if m:
        return datetime.strptime(m.group(1), "%Y-%m-%d").date()
    return None


def _ozel(ad, bolum):
    return ithal.eslesme_oku(ad).get(bolum, {})


def _satirlar(yol, alanlar, zorunlu, ozel, ad, bolum):
    basliklar, satirlar = ithal.tablo_oku(yol)
    harita, eksik = ithal.sutunlari_eslestir(basliklar, alanlar, zorunlu, ozel)
    return basliklar, satirlar, harita, eksik


def _eksik_hatasi(yol, eksik, basliklar, ad, bolum):
    raise BaglayiciHatasi(
        f"{os.path.basename(yol)}: zorunlu alan(lar) eşlenemedi: {', '.join(eksik)}. Dosyadaki sütunlar: {basliklar}. "
        f'Çözüm: veri/ithal/{ad}.eslesme.json içine {{"{bolum}": {{"{eksik[0]}": "<sütun adı>"}}}} yaz.')


# ---------- hakediş ----------

def hakedis_oku(kanal):
    yol = ithal.dosya_bul(kanal, "hakedis")
    basliklar, satirlar, harita, eksik = _satirlar(yol, HAKEDIS_ALANLARI, HAKEDIS_ZORUNLU, _ozel(kanal, "hakedis"),
                                                   kanal, "hakedis")
    if eksik:
        _eksik_hatasi(yol, eksik, basliklar, kanal, "hakedis")
    kayitlar = []
    for s in satirlar:
        net = ithal.tr_sayi(ithal._hucre(s, harita, "net"))
        brut = ithal.tr_sayi(ithal._hucre(s, harita, "brut"))
        if not net and not brut:
            continue
        kayitlar.append({
            "siparis_no": str(ithal._hucre(s, harita, "siparis_no")).strip() or None,
            "islem": str(ithal._hucre(s, harita, "islem")).strip() or None,
            "tarih": (tarih_coz(ithal._hucre(s, harita, "tarih")) or None),
            "odeme_tarihi": tarih_coz(ithal._hucre(s, harita, "odeme_tarihi")),
            "brut": brut, "komisyon": abs(ithal.tr_sayi(ithal._hucre(s, harita, "komisyon"))),
            "kargo": abs(ithal.tr_sayi(ithal._hucre(s, harita, "kargo"))),
            "hizmet": abs(ithal.tr_sayi(ithal._hucre(s, harita, "hizmet"))),
            "net": net,
            "odendi": _odendi_mi(ithal._hucre(s, harita, "durum")) if "durum" in harita else None,
        })
    return kayitlar, sorted(a for a in ("komisyon", "kargo", "hizmet", "odeme_tarihi", "brut") if a not in harita)


def _odendi_mi(d):
    t = ithal.normalize(d)
    if not t:
        return None
    if any(k in t for k in ("odenmedi", "bekl", "planl", "unpaid", "pending")):
        return False
    return any(k in t for k in ("odendi", "paid", "yatti", "tamam"))


def hakedis_ozeti(kayitlar, eksik_sutunlar):
    n = lambda a: round(sum(k[a] for k in kayitlar), 2)  # noqa: E731
    brut, komisyon = n("brut"), n("komisyon")
    gruplar = {}
    for k in kayitlar:
        anahtar = k["odeme_tarihi"].isoformat() if k["odeme_tarihi"] else None
        gruplar[anahtar] = round(gruplar.get(anahtar, 0.0) + k["net"], 2)
    return {
        "kayit": len(kayitlar), "brut": brut, "komisyon": komisyon, "kargo": n("kargo"), "hizmet": n("hizmet"),
        "net": n("net"),
        "efektif_komisyon_orani": round(komisyon / brut, 4) if brut and "komisyon" not in eksik_sutunlar else None,
        "odeme_gruplari": [{"odeme_tarihi": t, "net": v} for t, v in sorted(gruplar.items(), key=lambda x: x[0] or "")],
        "odendi_isaretli_net": round(sum(k["net"] for k in kayitlar if k["odendi"] is True), 2),
        "bekliyor_isaretli_net": round(sum(k["net"] for k in kayitlar if k["odendi"] is False), 2),
        "eksik_sutunlar": eksik_sutunlar,
        "kontrol": [k for k in _tutarsizliklar(kayitlar)][:20],
    }


def _tutarsizliklar(kayitlar):
    """brüt - komisyon - kargo - hizmet = net kontrolü (alanların hepsi doluysa)."""
    for k in kayitlar:
        if k["brut"] and (k["komisyon"] or k["kargo"] or k["hizmet"]):
            beklenen = round(k["brut"] - k["komisyon"] - k["kargo"] - k["hizmet"], 2)
            if abs(beklenen - k["net"]) > 0.05 and abs(k["brut"]) > 0:
                yield {"siparis_no": k["siparis_no"], "islem": k["islem"], "net": k["net"], "hesaplanan": beklenen,
                       "fark": round(k["net"] - beklenen, 2)}


# ---------- banka ----------

def banka_oku():
    yol = ithal.dosya_bul("banka", "ekstre")
    basliklar, satirlar, harita, eksik = _satirlar(yol, BANKA_ALANLARI, BANKA_ZORUNLU, _ozel("banka", "banka"),
                                                   "banka", "banka")
    if not eksik and not (set(harita) & {"tutar", "alacak"}):
        eksik = ["tutar"]
    if eksik:
        _eksik_hatasi(yol, eksik, basliklar, "banka", "banka")
    girisler = []
    for s in satirlar:
        t = tarih_coz(ithal._hucre(s, harita, "tarih"))
        tutar = ithal.tr_sayi(ithal._hucre(s, harita, "alacak")) if "alacak" in harita and \
            not ithal.tr_sayi(ithal._hucre(s, harita, "tutar")) else ithal.tr_sayi(ithal._hucre(s, harita, "tutar"))
        if t and tutar > 0:     # yalnız para girişleri (hakediş yatışı); çıkışlar okunmaz/saklanmaz
            girisler.append({"tarih": t, "tutar": round(tutar, 2),
                             "aciklama": maskele(ithal._hucre(s, harita, "aciklama"))})
    return girisler


def anahtar_kelimeler():
    ozel = ithal.eslesme_oku("finans").get("anahtar_kelimeler", {})
    return {k: [ithal.normalize(x) for x in (ozel.get(k) or v)] for k, v in ANAHTAR_KELIMELER.items()}


def mutabakat(hakedisler, girisler, bugun, tolerans, pencere):
    """Vadesi gelmiş ödeme gruplarını bankadaki girişlerle birebir eşleştirir (tutar + tarih penceresi)."""
    kelimeler = anahtar_kelimeler()
    kullanildi, eslesen, eslesmeyen, bekleyen, tarihsiz = set(), [], [], [], []
    beklenenler = []
    for kanal, ozet in hakedisler.items():
        for g in ozet["odeme_gruplari"]:
            if g["net"] <= 0:
                continue
            if g["odeme_tarihi"] is None:
                tarihsiz.append({"kanal": kanal, "net": g["net"]})
                continue
            beklenenler.append((kanal, date.fromisoformat(g["odeme_tarihi"]), g["net"]))
    for kanal, vade, net in sorted(beklenenler, key=lambda x: (x[1], x[0])):
        if vade > bugun:
            bekleyen.append({"kanal": kanal, "odeme_tarihi": vade.isoformat(), "net": net})
            continue
        adaylar = [(abs((b["tarih"] - vade).days), i, b) for i, b in enumerate(girisler)
                   if i not in kullanildi and abs(b["tutar"] - net) <= max(tolerans, 0.0)
                   and abs((b["tarih"] - vade).days) <= pencere]
        if adaylar:
            gun, i, b = min(adaylar, key=lambda x: (x[0], x[1]))
            kullanildi.add(i)
            aciklama = ithal.normalize(b["aciklama"])
            eslesen.append({"kanal": kanal, "odeme_tarihi": vade.isoformat(), "beklenen": net,
                            "banka_tarihi": b["tarih"].isoformat(), "banka_tutar": b["tutar"],
                            "fark": round(b["tutar"] - net, 2),
                            "aciklama_ipucu_uyuyor": any(k and k in aciklama for k in kelimeler.get(kanal, []))})
        else:
            eslesmeyen.append({"kanal": kanal, "odeme_tarihi": vade.isoformat(), "beklenen": net})
    artan = [{"tarih": b["tarih"].isoformat(), "tutar": b["tutar"], "aciklama": b["aciklama"]}
             for i, b in enumerate(girisler) if i not in kullanildi]
    return {
        "bugun": bugun.isoformat(), "tolerans_tl": tolerans, "pencere_gun": pencere,
        "eslesen": eslesen, "bankada_bulunamayan_hakedis": eslesmeyen, "vadesi_gelmemis": bekleyen,
        "odeme_tarihi_olmayan": tarihsiz,
        "bankada_eslesmeyen_giris_sayisi": len(artan),
        "bankada_eslesmeyen_girisler": artan[:GORUNUR_BANKA_SATIRI],
        "toplam_beklenen_vadesi_gelen": round(sum(e["beklenen"] for e in eslesen) + sum(e["beklenen"] for e in eslesmeyen), 2),
        "toplam_eslesen": round(sum(e["beklenen"] for e in eslesen), 2),
        "toplam_bulunamayan": round(sum(e["beklenen"] for e in eslesmeyen), 2),
    }


# ---------- çalıştırma ----------

def calistir(dizin=None, bugun=None, tolerans=VARSAYILAN_TOLERANS, pencere=VARSAYILAN_PENCERE):
    dizin = dizin or CIKTI_DIZINI
    bugun = bugun or date.today()
    hakedisler, hatalar, tarihler, yazilan = {}, {}, {}, []
    for kanal in KANALLAR:
        try:
            kayitlar, eksik = hakedis_oku(kanal)
        except BaglayiciHatasi as e:
            if not str(e).startswith("dosya yok"):    # rapor hiç konmamış kanal hata değil, atlanır
                hatalar[kanal] = str(e)
            continue
        hakedisler[kanal] = hakedis_ozeti(kayitlar, eksik)
        tarihler[kanal] = datetime.fromtimestamp(os.path.getmtime(ithal.dosya_bul(kanal, "hakedis"))).isoformat(timespec="seconds")
    banka, banka_hatasi = [], None
    try:
        banka = banka_oku()
        tarihler["banka"] = datetime.fromtimestamp(os.path.getmtime(ithal.dosya_bul("banka", "ekstre"))).isoformat(timespec="seconds")
    except BaglayiciHatasi as e:
        banka_hatasi = str(e)
        if not banka_hatasi.startswith("dosya yok"):
            hatalar["banka"] = banka_hatasi
    if not hakedisler and not banka and not hatalar:
        raise BaglayiciHatasi("hiç dosya yok: veri/ithal/<kanal>/hakedis.csv|xlsx ve/veya veri/ithal/banka/ekstre.csv|xlsx koy")
    mut = mutabakat(hakedisler, banka, bugun, tolerans, pencere) if hakedisler and banka else None
    notlar = ["Tüm hesaplar kodla yapıldı; yorumlayan model rakam uydurmaz.",
              "Bu bir kontrol raporudur: ödeme/itiraz kararı kullanıcıdadır."]
    if hakedisler and not banka:
        notlar.append("Banka ekstresi yok: mutabakat (bankada karşılık arama) yapılamadı, yalnız hakediş özeti var.")
    if banka and not hakedisler:
        notlar.append("Hakediş raporu yok: banka girişleri kanala bağlanamadı.")
    for kanal, h in hakedisler.items():
        if h["eksik_sutunlar"]:
            notlar.append(f"{kanal}: raporda şu sütun(lar) yok/eşlenmedi: {', '.join(h['eksik_sutunlar'])}.")
        if h["kontrol"]:
            notlar.append(f"{kanal}: {len(h['kontrol'])} satırda brüt-kesinti-net tutmuyor (kontrol alanına bak).")
    if hatalar:
        notlar.append("UYARI: bazı dosyalar okunamadı: " + "; ".join(f"{k}" for k in hatalar) + " (hatalar alanına bak).")
    ozet = {
        "olusturma": datetime.now().isoformat(timespec="seconds"), "dosya_tarihleri": tarihler,
        "kanallar": sorted(hakedisler), "hakedis_ozeti": {k: {a: v for a, v in h.items() if a not in ("odeme_gruplari", "kontrol")}
                                                          for k, h in hakedisler.items()},
        "mutabakat_ozeti": ({a: mut[a] for a in ("toplam_beklenen_vadesi_gelen", "toplam_eslesen", "toplam_bulunamayan",
                                                  "bankada_eslesmeyen_giris_sayisi")} if mut else None),
        "hatalar": hatalar, "not": " ".join(notlar),
    }
    yazilan.append(temel.yaz("hakedis.json", hakedisler, dizin))
    if mut:
        yazilan.append(temel.yaz("mutabakat.json", mut, dizin))
    yazilan.append(temel.yaz("ozet.json", ozet, dizin))
    return yazilan, hatalar


def sema_goster():
    import json
    sonuc = {}
    hedefler = [(k, "hakedis", HAKEDIS_ALANLARI, HAKEDIS_ZORUNLU, "hakedis") for k in KANALLAR] + \
               [("banka", "ekstre", BANKA_ALANLARI, BANKA_ZORUNLU, "banka")]
    for kanal, ad, alanlar, zorunlu, bolum in hedefler:
        try:
            yol = ithal.dosya_bul(kanal, ad)
        except BaglayiciHatasi:
            continue
        try:
            basliklar, _, harita, eksik = _satirlar(yol, alanlar, zorunlu, _ozel(kanal, bolum), kanal, bolum)
            sonuc[f"{kanal}/{ad}"] = {"sutunlar": basliklar, "eslesen": {a: basliklar[i] for a, i in harita.items()},
                                      "eslesmeyen_alanlar": sorted(set(alanlar) - set(harita)), "zorunlu_eksik": eksik}
        except BaglayiciHatasi as e:
            sonuc[f"{kanal}/{ad}"] = {"hata": str(e)}
    print(json.dumps(sonuc or {"bilgi": "veri/ithal/ altında hakedis/ekstre dosyası bulunamadı"}, ensure_ascii=False, indent=1))


def main():
    ap = argparse.ArgumentParser(description="Hakediş + banka mutabakatı (dosya tabanlı)")
    ap.add_argument("--tolerans", type=float, default=VARSAYILAN_TOLERANS, help="TL, eşleşme için izin verilen fark")
    ap.add_argument("--pencere", type=int, default=VARSAYILAN_PENCERE, help="gün, vade ile banka tarihi arası")
    ap.add_argument("--sema", action="store_true", help="yalnız sütun başlıkları ve eşleşme durumu")
    a = ap.parse_args()
    try:
        if a.sema:
            return sema_goster()
        yazilan, hatalar = calistir(tolerans=a.tolerans, pencere=a.pencere)
    except BaglayiciHatasi as e:
        raise SystemExit(f"Finans: {e}")
    for y in yazilan:
        print("yazıldı:", os.path.relpath(y, ortak.KOK))
    for k, h in hatalar.items():
        print(f"UYARI {k}: {h}", file=sys.stderr)


if __name__ == "__main__":
    main()
