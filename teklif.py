#!/usr/bin/env python3
"""B2B / HORECA teklif sistemi (Faz 5): fiyatı KOD hesaplar, ajan yalnız mail/metin taslağı yazar. Yalnız stdlib, ağ ve model yok.

Girdi: `veri/urunler.csv` (maliyet, ambalaj, desi, KDV, stok) + `veri/teklif.json` (B2B fiyat politikan; şablon:
veri/teklif.example.json). **Politika dosyası yoksa teklif hazırlanmaz**: örnek rakamlar sessizce kullanılmaz.

Fiyat (TL, KDV HARİÇ):
  liste      = elle girilmiş `fiyat_listesi[SKU]`  ya da  (maliyet + ambalaj) / (1 - hedef_marj_b2b)
  kademe     = adede göre iskonto (`kademeler`); iskontolu fiyat (maliyet+ambalaj)/(1-min_marj_b2b) altına İNMEZ (otomatik sınır)
  ekstra     = istekteki elle `ekstra_iskonto` (kullanıcı kararı); alt sınırın altına düşerse uyarı verilir, sınırlanmaz
Maliyeti boş ve elle fiyatı olmayan ürüne, KDV'si boş ürüne ya da katalogda olmayan SKU'ya teklif HAZIRLANMAZ (eksik veri listelenir).
Kargo: toplam desi için `kargo.tarife`den; tarife/desi yoksa tahmin edilmez, "ayrıca bildirilir" yazılır.

Çıktılar (`cikti/teklifler/`, git'e girmez):
  <no>-<müşteri>.html / .md   MÜŞTERİ kopyası: maliyet, marj, iç uyarı YOK (testle doğrulanır)
  <no>-ic.md                  İÇ analiz: satır marjları, alt sınır uyarıları, stok yetersizliği
Teklif göndermek (mail, WhatsApp) kullanıcıdadır; sistem göndermez. IBAN teklife yazılmaz.

python teklif.py --istek istek.json      # {"musteri": "...", "yetkili": "...", "kalemler": [{"sku": "...", "adet": 24}], "not": "", "ekstra_iskonto": 0}
python teklif.py --liste
"""
import argparse
import html
import json
import os
import re
import sys
import unicodedata
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import ortak  # noqa: E402
from baglayicilar import analiz, temel  # noqa: E402

AYAR_DOSYASI = os.path.join(ortak.KOK, "veri", "teklif.json")
CIKTI_DIZINI = os.path.join(ortak.CIKTI_DIZINI, "teklifler")
NO_DESENI = re.compile(r"^T-\d{8}-\d{3,4}$")
MAKS_KALEM = 40
MAKS_ADET = 100_000


class TeklifHatasi(Exception):
    pass


def ayar_yukle(yol=None):
    yol = yol or AYAR_DOSYASI
    try:
        with open(yol, encoding="utf-8") as f:
            a = json.load(f)
    except FileNotFoundError as e:
        raise TeklifHatasi("veri/teklif.json yok: B2B fiyat politikanı yaz (şablon: veri/teklif.example.json). "
                           "Örnek rakamlar bilerek kullanılmaz.") from e
    except ValueError as e:
        raise TeklifHatasi(f"veri/teklif.json okunamadı: {e}") from e
    for k in ("hedef_marj_b2b", "min_marj_b2b"):
        v = a.get(k)
        if not isinstance(v, (int, float)) or not 0 <= v < 1:
            raise TeklifHatasi(f"veri/teklif.json: {k} 0 ile 1 arasında bir oran olmalı")
    if a["min_marj_b2b"] > a["hedef_marj_b2b"]:
        raise TeklifHatasi("min_marj_b2b hedef_marj_b2b'den büyük olamaz")
    a.setdefault("kademeler", [{"min_adet": 1, "iskonto": 0.0}])
    for kd in a["kademeler"]:
        if not (isinstance(kd.get("min_adet"), int) and isinstance(kd.get("iskonto"), (int, float)) and 0 <= kd["iskonto"] < 1):
            raise TeklifHatasi("kademeler: {min_adet: tam sayı, iskonto: 0-1 oranı} olmalı")
    a.setdefault("fiyat_listesi", {})
    a.setdefault("kargo", {})
    a.setdefault("sirket", {})
    a.setdefault("gecerlilik_gun", 15)
    return a


def para(x):
    return format(x, ",.2f").replace(",", "X").replace(".", ",").replace("X", ".")


def kademe_iskonto(kademeler, adet):
    uygun = [k for k in kademeler if adet >= k["min_adet"]]
    return max(uygun, key=lambda k: k["min_adet"])["iskonto"] if uygun else 0.0


def _sayi(x):
    return analiz.sayi(x)


def satir_hesapla(m, sku, adet, ayar, ekstra):
    """Tek kalem: (satır, eksik_listesi). Satır boşsa eksik doludur."""
    eksik = []
    maliyet, ambalaj = _sayi(m.get("birim_maliyet_tl")), _sayi(m.get("ambalaj_maliyet_tl")) or 0.0
    kdv = _sayi(m.get("kdv_orani"))
    elle = ayar["fiyat_listesi"].get(sku)
    if maliyet is None and elle is None:
        eksik.append("birim_maliyet_tl (ya da veri/teklif.json fiyat_listesi)")
    if kdv is None:
        eksik.append("kdv_orani")
    if eksik:
        return None, eksik
    kdv = kdv / 100 if kdv >= 1 else kdv
    tam_maliyet = (maliyet + ambalaj) if maliyet is not None else None
    liste = float(elle) if elle is not None else tam_maliyet / (1 - ayar["hedef_marj_b2b"])
    alt = tam_maliyet / (1 - ayar["min_marj_b2b"]) if tam_maliyet is not None else None
    d = kademe_iskonto(ayar["kademeler"], adet)
    fiyat = liste * (1 - d)
    uyarilar = []
    if alt is not None and fiyat < alt:
        fiyat, d = alt, max(1 - alt / liste, 0.0)
        uyarilar.append("kademe iskontosu min marj alt sınırında kesildi")
    if ekstra:
        fiyat *= (1 - ekstra)
        if alt is not None and fiyat < alt - 1e-9:
            uyarilar.append("elle iskonto min marj alt sınırının ALTINDA")
    fiyat = round(fiyat, 2)
    tutar = round(fiyat * adet, 2)
    satir = {"sku": sku, "ad": " ".join(x for x in (m.get("urun_adi"), m.get("hacim"), m.get("ambalaj")) if x), "adet": adet,
             "liste_fiyat": round(liste, 2), "kademe_iskonto": round(d, 4), "ekstra_iskonto": ekstra, "birim_fiyat": fiyat,
             "tutar": tutar, "kdv_orani": kdv, "kdv_tutar": round(tutar * kdv, 2), "desi": _sayi(m.get("desi")),
             "uyarilar": uyarilar}
    if tam_maliyet is not None:
        satir["maliyet"] = round(tam_maliyet, 2)
        satir["marj_tl"] = round((fiyat - tam_maliyet) * adet, 2)
        satir["marj_orani"] = round((fiyat - tam_maliyet) / fiyat, 4) if fiyat else None
    else:
        satir["uyarilar"].append("maliyet bilinmiyor: marj hesaplanamadı (elle fiyat)")
    stok = _sayi(m.get("stok_adet"))
    satir["stok_yetersiz"] = stok is not None and adet > stok
    satir["stok"] = stok
    return satir, []


def _dogrula(istek):
    if not isinstance(istek, dict):
        raise TeklifHatasi("istek bir nesne olmalı")
    musteri = str(istek.get("musteri") or "").strip()
    if not musteri or len(musteri) > 120:
        raise TeklifHatasi("musteri gerekli (en çok 120 karakter)")
    kal = istek.get("kalemler")
    if not isinstance(kal, list) or not kal or len(kal) > MAKS_KALEM:
        raise TeklifHatasi(f"kalemler 1-{MAKS_KALEM} öğeli bir liste olmalı")
    birlesik = {}
    for k in kal:
        sku, adet = (k.get("sku") if isinstance(k, dict) else None), (k.get("adet") if isinstance(k, dict) else None)
        if not isinstance(sku, str) or not sku.strip() or isinstance(adet, bool) or not isinstance(adet, int) \
                or not 1 <= adet <= MAKS_ADET:
            raise TeklifHatasi(f"geçersiz kalem (sku metin, adet 1-{MAKS_ADET} tam sayı): {str(k)[:80]}")
        birlesik[sku.strip()] = birlesik.get(sku.strip(), 0) + adet
    ekstra = istek.get("ekstra_iskonto", 0) or 0
    if isinstance(ekstra, bool) or not isinstance(ekstra, (int, float)) or not 0 <= ekstra <= 0.3:
        raise TeklifHatasi("ekstra_iskonto 0 ile 0.30 arasında bir oran olmalı")
    return {"musteri": musteri, "yetkili": str(istek.get("yetkili") or "").strip()[:120],
            "not": str(istek.get("not") or "").strip()[:500], "kalemler": birlesik, "ekstra": float(ekstra)}


def kargo_hesapla(satirlar, ara_toplam, ayar):
    k = ayar["kargo"]
    ucretsiz = k.get("ucretsiz_esik_tl")
    if isinstance(ucretsiz, (int, float)) and ara_toplam >= ucretsiz:
        return {"durum": "ucretsiz", "tl": 0.0, "kdv_orani": 0.0, "metin": "Nakliye: ücretsiz"}
    if k.get("tarife") and all(s["desi"] is not None for s in satirlar):
        toplam_desi = sum(s["desi"] * s["adet"] for s in satirlar)
        tl = analiz.kargo_tl(k["tarife"], toplam_desi)
        if tl is not None:
            kdv = k.get("kdv_orani", 20)
            kdv = kdv / 100 if kdv >= 1 else kdv
            return {"durum": "hesaplandi", "tl": round(tl, 2), "kdv_orani": kdv, "toplam_desi": toplam_desi,
                    "metin": f"Nakliye ({toplam_desi:g} desi)"}
    return {"durum": "belirsiz", "tl": 0.0, "kdv_orani": 0.0,
            "metin": k.get("aciklama") or "Nakliye bedeli sipariş onayında ayrıca bildirilir."}


def teklif_hazirla(istek, ayar=None, katalog=None, simdi=None):
    """Saf hesap (dosya yazmaz). TeklifHatasi: eksik veri / geçersiz istek."""
    ayar = ayar or ayar_yukle()
    simdi = simdi or datetime.now()
    i = _dogrula(istek)
    katalog = katalog if katalog is not None else analiz.katalog_oku()
    satirlar, eksik = [], {}
    for sku, adet in i["kalemler"].items():
        m = katalog.get(sku)
        if m is None:
            eksik[sku] = ["katalogda yok (veri/urunler.csv)"]
            continue
        satir, e = satir_hesapla(m, sku, adet, ayar, i["ekstra"])
        if e:
            eksik[sku] = e
        else:
            satirlar.append(satir)
    if eksik:
        raise TeklifHatasi("Teklif hazırlanamadı, eksik veri: " + "; ".join(f"{s}: {', '.join(e)}" for s, e in eksik.items()))
    ara = round(sum(s["tutar"] for s in satirlar), 2)
    kargo = kargo_hesapla(satirlar, ara, ayar)
    kdv_gruplari = {}
    for s in satirlar:
        kdv_gruplari[s["kdv_orani"]] = round(kdv_gruplari.get(s["kdv_orani"], 0) + s["kdv_tutar"], 2)
    if kargo["tl"]:
        kdv_gruplari[kargo["kdv_orani"]] = round(kdv_gruplari.get(kargo["kdv_orani"], 0) + kargo["tl"] * kargo["kdv_orani"], 2)
    toplam_kdv = round(sum(kdv_gruplari.values()), 2)
    toplam = round(ara + kargo["tl"] + toplam_kdv, 2)
    maliyetli = [s for s in satirlar if "marj_tl" in s]
    marj_tl = round(sum(s["marj_tl"] for s in maliyetli), 2)
    marj_ciro = sum(s["tutar"] for s in maliyetli)
    ic = {"marj_tl": marj_tl, "marj_orani": round(marj_tl / marj_ciro, 4) if marj_ciro else None,
          "marj_hesaplanamayan_kalem": [s["sku"] for s in satirlar if "marj_tl" not in s],
          "alt_sinir_uyarisi": [s["sku"] for s in satirlar if any("ALTINDA" in u for u in s["uyarilar"])],
          "stok_yetersiz": [{"sku": s["sku"], "istenen": s["adet"], "stok": s["stok"]} for s in satirlar if s["stok_yetersiz"]],
          "min_marj": ayar["min_marj_b2b"], "hedef_marj": ayar["hedef_marj_b2b"]}
    return {"musteri": i["musteri"], "yetkili": i["yetkili"], "not": i["not"], "tarih": simdi.date().isoformat(),
            "gecerlilik": (simdi.date() + timedelta(days=int(ayar["gecerlilik_gun"]))).isoformat(), "satirlar": satirlar,
            "ara_toplam": ara, "kargo": kargo, "kdv_gruplari": {str(k): v for k, v in sorted(kdv_gruplari.items())},
            "toplam_kdv": toplam_kdv, "genel_toplam": toplam, "ic": ic,
            "sirket": ayar["sirket"], "teslim": ayar.get("teslim"), "odeme": ayar.get("odeme"), "dipnot": ayar.get("dipnot")}


# ---------- belge üretimi (müşteri kopyasında maliyet/marj YOK) ----------

def _e(x):
    return html.escape(str(x if x is not None else ""))


def musteri_md(t, no):
    s = t["sirket"]
    o = [f"# Fiyat Teklifi {no}", "", f"**{s.get('unvan', '')}** · {s.get('marka', '')}",
         f"{s.get('eposta', '')} · {s.get('telefon', '')} · {s.get('web', '')}", "",
         f"**Müşteri:** {t['musteri']}" + (f" · İlgili: {t['yetkili']}" if t["yetkili"] else ""),
         f"**Tarih:** {t['tarih']} · **Geçerlilik:** {t['gecerlilik']}", "",
         "| Ürün | Adet | Birim fiyat (TL) | İskonto | Tutar (TL) | KDV |", "|---|---:|---:|---:|---:|---:|"]
    for x in t["satirlar"]:
        isk = x["liste_fiyat"] and round((1 - x["birim_fiyat"] / x["liste_fiyat"]) * 100)
        o.append(f"| {x['ad']} | {x['adet']} | {para(x['birim_fiyat'])} | {'%' + str(isk) if isk else '—'} | {para(x['tutar'])} | %{x['kdv_orani'] * 100:g} |")
    o += ["", f"Ara toplam (KDV hariç): **{para(t['ara_toplam'])} TL**"]
    o.append(f"{t['kargo']['metin']}" + (f": {para(t['kargo']['tl'])} TL" if t["kargo"]["durum"] == "hesaplandi" else ""))
    for oran, tutar in t["kdv_gruplari"].items():
        o.append(f"KDV %{float(oran) * 100:g}: {para(tutar)} TL")
    o += [f"**Genel toplam: {para(t['genel_toplam'])} TL**" + ("" if t["kargo"]["durum"] != "belirsiz" else " (nakliye hariç)"), ""]
    if t["not"]:
        o += [f"Not: {t['not']}", ""]
    for k in ("teslim", "odeme", "dipnot"):
        if t.get(k):
            o.append(f"- {t[k]}")
    return "\n".join(o) + "\n"


def musteri_html(t, no):
    s = t["sirket"]
    satir = ""
    for x in t["satirlar"]:
        isk = x["liste_fiyat"] and round((1 - x["birim_fiyat"] / x["liste_fiyat"]) * 100)
        satir += (f"<tr><td>{_e(x['ad'])}</td><td class=n>{x['adet']}</td><td class=n>{para(x['birim_fiyat'])}</td>"
                  f"<td class=n>{'%' + str(isk) if isk else '—'}</td><td class=n>{para(x['tutar'])}</td>"
                  f"<td class=n>%{x['kdv_orani'] * 100:g}</td></tr>")
    kdv = "".join(f"<tr><td colspan=4></td><td class=n>KDV %{float(o) * 100:g}</td><td class=n>{para(v)}</td></tr>"
                  for o, v in t["kdv_gruplari"].items())
    kargo = t["kargo"]
    kargo_satir = (f"<tr><td colspan=4></td><td class=n>{_e(kargo['metin'])}</td><td class=n>{para(kargo['tl'])}</td></tr>"
                   if kargo["durum"] == "hesaplandi" else
                   f"<tr><td colspan=6 class=s>{_e(kargo['metin'])}</td></tr>")
    notlar = "".join(f"<li>{_e(t[k])}</li>" for k in ("teslim", "odeme", "dipnot") if t.get(k))
    return f"""<!doctype html><html lang="tr"><head><meta charset="utf-8"><title>Teklif {_e(no)}</title>
<style>body{{font:14px/1.5 system-ui,Segoe UI,sans-serif;color:#23261f;max-width:820px;margin:24px auto;padding:0 18px}}
h1{{font-size:22px;margin:0}}.ust{{display:flex;justify-content:space-between;gap:20px;border-bottom:3px solid #4a5d23;padding-bottom:10px;margin-bottom:14px}}
.s{{color:#5b5f55;font-size:13px}}table{{border-collapse:collapse;width:100%;margin:12px 0}}th,td{{border-bottom:1px solid #d9dccf;padding:6px 8px;text-align:left}}
th{{background:#eef2e4}}td.n,th.n{{text-align:right;white-space:nowrap}}.top{{font-size:16px;font-weight:650}}@media print{{body{{margin:0}}}}</style></head><body>
<div class="ust"><div><h1>Fiyat Teklifi</h1><div class="s">{_e(no)}</div></div>
<div class="s" style="text-align:right"><b>{_e(s.get('unvan'))}</b><br>{_e(s.get('marka'))}<br>{_e(s.get('eposta'))} · {_e(s.get('telefon'))}<br>{_e(s.get('web'))}</div></div>
<p><b>Müşteri:</b> {_e(t['musteri'])}{(' · İlgili: ' + _e(t['yetkili'])) if t['yetkili'] else ''}<br>
<b>Tarih:</b> {_e(t['tarih'])} · <b>Geçerlilik:</b> {_e(t['gecerlilik'])}</p>
<table><tr><th>Ürün</th><th class=n>Adet</th><th class=n>Birim fiyat (TL)</th><th class=n>İskonto</th><th class=n>Tutar (TL)</th><th class=n>KDV</th></tr>{satir}
<tr><td colspan=4></td><td class=n><b>Ara toplam</b></td><td class=n><b>{para(t['ara_toplam'])}</b></td></tr>{kargo_satir}{kdv}
<tr><td colspan=4></td><td class="n top">Genel toplam</td><td class="n top">{para(t['genel_toplam'])} TL</td></tr></table>
{('<p>' + _e(t['not']) + '</p>') if t['not'] else ''}<ul class="s">{notlar}</ul></body></html>"""


def ic_md(t, no):
    ic = t["ic"]
    o = [f"# İÇ ANALİZ — {no} (müşteriye GÖNDERİLMEZ)", "", f"Müşteri: {t['musteri']} · {t['tarih']}", "",
         "| SKU | Adet | Maliyet | Birim fiyat | Marj TL | Marj % | Uyarı |", "|---|---:|---:|---:|---:|---:|---|"]
    for x in t["satirlar"]:
        o.append(f"| {x['sku']} | {x['adet']} | {para(x['maliyet']) if 'maliyet' in x else '—'} | {para(x['birim_fiyat'])} | "
                 f"{para(x['marj_tl']) if 'marj_tl' in x else '—'} | "
                 f"{('%' + format(x['marj_orani'] * 100, '.1f')) if x.get('marj_orani') is not None else '—'} | {'; '.join(x['uyarilar']) or '—'} |")
    o += ["", f"**Toplam marj:** {para(ic['marj_tl'])} TL · "
          + (f"%{ic['marj_orani'] * 100:.1f}" if ic["marj_orani"] is not None else "—")
          + f" (hedef %{ic['hedef_marj'] * 100:.0f}, alt sınır %{ic['min_marj'] * 100:.0f})"]
    if ic["alt_sinir_uyarisi"]:
        o.append(f"- ⚠ Elle iskonto alt sınırın altında: {', '.join(ic['alt_sinir_uyarisi'])}")
    if ic["marj_hesaplanamayan_kalem"]:
        o.append(f"- Marjı hesaplanamayan (maliyet yok): {', '.join(ic['marj_hesaplanamayan_kalem'])}")
    for s in ic["stok_yetersiz"]:
        o.append(f"- ⚠ Stok yetersiz: {s['sku']} istenen {s['istenen']}, stok {s['stok']:g}")
    return "\n".join(o) + "\n"


# ---------- kayıt ----------

def _slug(s):
    t = unicodedata.normalize("NFKD", s.translate(str.maketrans("ıİşŞğĞüÜöÖçÇ", "iissgguuoocc"))).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", t.lower()).strip("-")[:40] or "musteri"


def _sonraki_no(simdi, dizin):
    yol = os.path.join(dizin, "teklif_sayac.json")
    try:
        with open(yol, encoding="utf-8") as f:
            d = json.load(f)
    except (OSError, ValueError):
        d = {}
    gun = f"{simdi:%Y%m%d}"
    n = d.get("n", 0) + 1 if d.get("gun") == gun else 1
    os.makedirs(dizin, exist_ok=True)
    with open(yol, "w", encoding="utf-8") as f:
        json.dump({"gun": gun, "n": n}, f)
    return f"T-{gun}-{n:03d}"


def olustur(istek, ayar=None, katalog=None, simdi=None, cikti_dizini=None, durum_dizini=None):
    """Teklifi hesaplar ve dosyalara yazar. Dönüş: teklif sözlüğü + no + dosyalar."""
    simdi = simdi or datetime.now()
    t = teklif_hazirla(istek, ayar, katalog, simdi)
    cikti = cikti_dizini or CIKTI_DIZINI
    durum = durum_dizini or ortak.DURUM_DIZINI
    os.makedirs(cikti, exist_ok=True)
    no = _sonraki_no(simdi, durum)
    ad = f"{no}-{_slug(t['musteri'])}"
    dosyalar = {"musteri_html": f"{ad}.html", "musteri_md": f"{ad}.md", "ic": f"{no}-ic.md"}
    for anahtar, icerik in (("musteri_html", musteri_html(t, no)), ("musteri_md", musteri_md(t, no)), ("ic", ic_md(t, no))):
        with open(os.path.join(cikti, dosyalar[anahtar]), "w", encoding="utf-8") as f:
            f.write(icerik)
    kayit = {"no": no, "tarih": t["tarih"], "musteri": t["musteri"], "genel_toplam": t["genel_toplam"],
             "marj_orani": t["ic"]["marj_orani"], "dosyalar": dosyalar}
    yol = os.path.join(durum, "teklifler.json")
    try:
        with open(yol, encoding="utf-8") as f:
            liste = json.load(f)
    except (OSError, ValueError):
        liste = []
    liste.append(kayit)
    with open(yol, "w", encoding="utf-8") as f:
        json.dump(liste[-500:], f, ensure_ascii=False, indent=1)
    return {**t, "no": no, "dosyalar": dosyalar}


def liste(durum_dizini=None):
    try:
        with open(os.path.join(durum_dizini or ortak.DURUM_DIZINI, "teklifler.json"), encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return []


def katalog_ozeti(katalog=None):
    """Arayüz için: maliyet YOK, yalnız sku/ad/stok."""
    katalog = katalog if katalog is not None else analiz.katalog_oku()
    return [{"sku": s, "ad": " ".join(x for x in (m.get("urun_adi"), m.get("hacim"), m.get("ambalaj")) if x),
             "stok": _sayi(m.get("stok_adet"))} for s, m in katalog.items()]


def main():
    ap = argparse.ArgumentParser(description="B2B teklif")
    ap.add_argument("--istek", help="istek JSON dosyası")
    ap.add_argument("--liste", action="store_true")
    a = ap.parse_args()
    try:
        if a.liste:
            for k in liste():
                print(f"{k['no']}  {k['tarih']}  {k['musteri']}  {para(k['genel_toplam'])} TL")
            return
        if not a.istek:
            ap.print_help()
            return
        with open(a.istek, encoding="utf-8") as f:
            t = olustur(json.load(f))
    except (TeklifHatasi, temel.BaglayiciHatasi, OSError, ValueError) as e:
        raise SystemExit(f"Teklif: {e}")
    print(f"teklif {t['no']}: {para(t['genel_toplam'])} TL (KDV dahil)")
    for ad, yol in t["dosyalar"].items():
        print(f"  {ad}: cikti/teklifler/{yol}")
    if t["ic"]["alt_sinir_uyarisi"] or t["ic"]["stok_yetersiz"]:
        print("  ⚠ iç analizde uyarı var:", os.path.join("cikti/teklifler", t["dosyalar"]["ic"]))


if __name__ == "__main__":
    main()
