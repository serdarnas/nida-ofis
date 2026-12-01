"""nidazeytin.com XML içe aktarıcısı ve kanallar arası fiyat karşılaştırması testleri (ağ yok, geçici dizin).

python -m unittest discover -s testler -v
"""
import csv
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from baglayicilar import analiz, site_xml as s, temel  # noqa: E402

XML = """<?xml version="1.0" encoding="utf-8"?>
<Urunler>
<Urun><Kod>sele1kg</Kod><Tedarikci></Tedarikci><Barkod>8683628230008</Barkod><Baslik>Kuru Sele Siyah Zeytin 1 kg</Baslik>
<KisaTanim>Kısa</KisaTanim><Kategori>ZEYTİN &gt; Siyah Zeytin</Kategori><Marka>Nida Zeytin</Marka><Fiyat>200.00</Fiyat><Indirim>180.00</Indirim>
<IndirimOran>10.00</IndirimOran><ParaBirimi>TL</ParaBirimi><Stok>500</Stok><Durum>1</Durum><Kdv>1</Kdv><Desi>1.00</Desi>
<Aciklama>&lt;h3&gt;Başlık&lt;/h3&gt;&lt;p&gt;Edremit&amp;#39;in zeytini&lt;/p&gt;</Aciklama>
<Resimler><Resim1>http://www.nidazeytin.com/img/a.jpg</Resim1><Resim2></Resim2></Resimler><Varyantlar></Varyantlar></Urun>
<Urun><Kod>yag5l</Kod><Barkod></Barkod><Baslik>Natürel Sızma Zeytinyağı 5 L</Baslik><Kategori>ZEYTİNYAĞI</Kategori><Fiyat>1,561.70</Fiyat>
<Indirim>1,561.70</Indirim><ParaBirimi>TL</ParaBirimi><Stok>3</Stok><Durum>1</Durum><Kdv>1</Kdv><Desi>5.00</Desi><Aciklama></Aciklama>
<Resimler></Resimler><Varyantlar><Varyant><Name>Kalibre</Name><Value>XL</Value><VaryantBarcode>86836</VaryantBarcode><Stok>10</Stok><Price>477.79</Price></Varyant></Varyantlar></Urun>
<Urun><Kod>gizli</Kod><Barkod>1</Barkod><Baslik>Pasif</Baslik><Fiyat>10</Fiyat><Indirim>10</Indirim><ParaBirimi>TL</ParaBirimi><Stok>0</Stok><Durum>0</Durum><Kdv>20</Kdv></Urun>
<Urun><Kod>sele1kg</Kod><Baslik>tekrar eden kod yok sayılır</Baslik><Fiyat>1</Fiyat></Urun>
</Urunler>""".encode("utf-8")


class SahteIstemci:
    def __init__(self, ham=XML):
        self.ham, self.cagrilar = ham, []

    def al_ham(self, url, sorgu, etiket):
        self.cagrilar.append(url)
        return self.ham


class SiteXmlTesti(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        p = mock.patch.object(temel, "URUNLER_CSV", os.path.join(self.t.name, "urunler.csv"))
        p.start()
        self.addCleanup(p.stop)

    def test_urun_alanlari(self):
        u = s.urunleri_oku(s.xml_coz(XML))
        self.assertEqual([x["sku"] for x in u], ["sele1kg", "yag5l", "gizli"])        # tekrar eden kod atıldı
        a, b, c = u
        self.assertEqual((a["liste_fiyati"], a["satis_fiyati"], a["para_birimi"], a["stok"], a["satista"]), (200.0, 180.0, "TRY", 500, True))
        self.assertEqual(a["kategori"], "ZEYTİN > Siyah Zeytin")
        self.assertEqual((a["gorsel_sayisi"], a["gorsel"]), (1, "http://www.nidazeytin.com/img/a.jpg"))
        self.assertGreater(a["aciklama_uzunluk"], 5)                                   # HTML etiketleri ve varlıklar temizlendi
        self.assertEqual(b["liste_fiyati"], 1561.70)                                   # binlik virgülü
        self.assertEqual((b["barkod"], b["stok"], b["gorsel_sayisi"]), ("", 3, 0))
        self.assertEqual(b["varyantlar"], [{"ad": "Kalibre", "deger": "XL", "barkod": "86836", "stok": 10, "fiyat": 477.79}])
        self.assertEqual((c["arsivli"], c["satista"]), (True, False))

    def test_site_kalitesi(self):
        k = s.site_kalitesi(s.urunleri_oku(s.xml_coz(XML)))
        self.assertEqual((k["urun"], k["aktif"]), (3, 2))
        self.assertEqual(k["barkodsuz"], ["yag5l"])
        self.assertEqual(k["gorselsiz"], ["yag5l"])
        self.assertEqual(k["tek_gorsel"], ["sele1kg"])
        self.assertEqual(k["http_gorsel"], ["sele1kg"])
        self.assertEqual(k["varyantli"], ["yag5l"])
        self.assertIn("sele1kg", k["kisa_aciklama"])

    def test_xxe_ve_dogru_kok(self):
        for kotu in (b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "bbbb">]><Urunler><Urun><Kod>&a;</Kod></Urun></Urunler>',
                     b"<!DOCTYPE Urunler><Urunler/>", b"<Urunler><!ENTITY x></Urunler>"):
            with self.assertRaises(temel.BaglayiciHatasi):
                s.xml_coz(kotu)
        with self.assertRaises(temel.BaglayiciHatasi):
            s.xml_coz(b"<baska/>")
        with self.assertRaises(temel.BaglayiciHatasi):
            s.xml_coz(b"<Urunler><Urun>")
        with self.assertRaises(temel.BaglayiciHatasi):
            s.urunleri_oku(s.xml_coz(b"<Urunler></Urunler>"))

    def test_adres_yalniz_nidazeytin_https(self):
        with mock.patch.dict(os.environ, {"NIDAZEYTIN_XML_URL": ""}):
            self.assertEqual(s.xml_adresi(), s.VARSAYILAN_URL)
        for kotu in ("http://www.nidazeytin.com/x.xml", "https://evil.example.com/x.xml", "https://nidazeytin.com.evil.com/x"):
            with mock.patch.dict(os.environ, {"NIDAZEYTIN_XML_URL": kotu}):
                with self.assertRaises(temel.BaglayiciHatasi):
                    s.xml_adresi()

    def test_istemci_host_beyaz_listesi_ve_ham_yanit(self):
        ist = temel.HttpIstemci(s.IZINLI_HOSTLAR, {}, http_al=lambda u, b: (200, XML), uyku=lambda x: None)
        self.assertEqual(ist.al_ham("https://www.nidazeytin.com/x.xml", {}, "xml"), XML)
        for kotu in ("https://evil.example.com/x.xml", "http://www.nidazeytin.com/x.xml"):
            with self.assertRaises(temel.BaglayiciHatasi):
                ist.al_ham(kotu, {}, "xml")
        hata = temel.HttpIstemci(s.IZINLI_HOSTLAR, {}, http_al=lambda u, b: (404, b""), uyku=lambda x: None)
        with self.assertRaises(temel.BaglayiciHatasi):
            hata.al_ham("https://www.nidazeytin.com/x.xml", {}, "xml")

    def test_calistir_cikti_ve_ozet(self):
        ist = SahteIstemci()
        with tempfile.TemporaryDirectory() as d:
            yazilan, urunler, _ = s.calistir(ist, dizin=d)
            self.assertEqual(sorted(os.path.basename(y) for y in yazilan), ["ozet.json", "siparisler.json", "urunler.json"])
            with open(os.path.join(d, "ozet.json"), encoding="utf-8") as f:
                o = json.load(f)
            with open(os.path.join(d, "siparisler.json"), encoding="utf-8") as f:
                self.assertEqual(json.load(f), [])
        self.assertEqual(ist.cagrilar, [s.VARSAYILAN_URL])
        self.assertEqual([x["sku"] for x in o["dusuk_stok"]], ["yag5l"])                # stok 3 <= 5, aktif (pasif ürün hariç)
        self.assertIsNone(o["bekleyen_soru"])
        self.assertEqual(o["site_kalitesi"]["barkodsuz"], ["yag5l"])
        self.assertIn("KDV dahil", o["not"])

    def test_katalog_birlestirme_maliyete_ve_stoga_dokunmaz(self):
        urunler = s.urunleri_oku(s.xml_coz(XML))
        with tempfile.TemporaryDirectory() as d:
            ilk = s.katalog_birlestir(urunler, d)
            self.assertEqual((ilk["eklenen"], ilk["toplam"]), (3, 3))
            yol = os.path.join(d, "urunler.local.csv")
            with open(yol, encoding="utf-8", newline="") as f:
                satirlar = {r["sku"]: r for r in csv.DictReader(f)}
            a = satirlar["sele1kg"]
            self.assertEqual((a["urun_adi"], a["barkod"], a["desi"], a["kdv_orani"], a["site_fiyat_tl"], a["kategori"]),
                             ("Kuru Sele Siyah Zeytin 1 kg", "8683628230008", "1", "1", "180.00", "zeytin"))
            self.assertEqual((a["birim_maliyet_tl"], a["ambalaj_maliyet_tl"], a["stok_adet"], a["min_stok"]), ("", "", "", ""))
            # kullanıcı değer girer; site değişir; yeniden birleştirmede kullanıcı değerleri ezilmez, boşlar dolar
            satirlar["sele1kg"].update({"birim_maliyet_tl": "95", "stok_adet": "40", "urun_adi": "Benim adım", "min_stok": "5"})
            satirlar["yag5l"]["barkod"] = ""
            with open(yol, "w", encoding="utf-8", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(satirlar["sele1kg"].keys()))
                w.writeheader()
                w.writerows(satirlar.values())
            urunler[1]["barkod"] = "999"
            ikinci = s.katalog_birlestir(urunler, d)
            self.assertEqual((ikinci["eklenen"], ikinci["guncellenen"]), (0, 1))
            with open(yol, encoding="utf-8", newline="") as f:
                son = {r["sku"]: r for r in csv.DictReader(f)}
            self.assertEqual((son["sele1kg"]["birim_maliyet_tl"], son["sele1kg"]["stok_adet"], son["sele1kg"]["urun_adi"]),
                             ("95", "40", "Benim adım"))
            self.assertEqual(son["yag5l"]["barkod"], "999")

    def test_yerel_katalog_sablonun_yerine_okunur(self):
        d = self.t.name
        with open(os.path.join(d, "urunler.csv"), "w", encoding="utf-8") as f:
            f.write("sku,birim_maliyet_tl\nSABLON,1\n")
        self.assertEqual(list(temel.katalog_oku()), ["SABLON"])
        with open(os.path.join(d, "urunler.local.csv"), "w", encoding="utf-8-sig") as f:      # BOM'lu (Excel) da okunur
            f.write("sku,birim_maliyet_tl\nGERCEK,60\n")
        self.assertEqual(list(temel.katalog_oku()), ["GERCEK"])
        self.assertEqual(list(analiz.katalog_oku()), ["GERCEK"])

    def test_sema_icerik_basmaz(self):
        import io
        tampon = io.StringIO()
        with mock.patch("sys.stdout", tampon):
            s.sema_goster(SahteIstemci())
        c = json.loads(tampon.getvalue())
        self.assertEqual((c["kok"], c["urun"]), ("Urunler", 4))
        self.assertIn("Kod", c["etiketler"])
        self.assertNotIn("sele1kg", tampon.getvalue())


class FiyatKarsilastirmaTesti(unittest.TestCase):
    KAT = {"A": {"sku": "A", "barkod": "111", "trendyol_kodu": "TY-A"}, "B": {"sku": "B", "barkod": "222"}, "C": {"sku": "C", "barkod": ""}}

    def kanal(self, urunler):
        return {"urunler": urunler, "siparisler": []}

    def test_fark_esigi_ve_filtreler(self):
        kanallar = {
            "nidazeytin": self.kanal([{"sku": "A", "satis_fiyati": 200, "satista": True}, {"sku": "B", "satis_fiyati": 100, "satista": True},
                                      {"sku": "C", "satis_fiyati": 100, "satista": True}]),
            "trendyol": self.kanal([{"sku": "TY-A", "satis_fiyati": 260, "satista": True}, {"sku": "B", "satis_fiyati": 110, "satista": True}]),
            "ozon": self.kanal([{"sku": "A", "satis_fiyati": 5000, "para_birimi": "RUB", "satista": True}]),     # TL değil: dışarıda
            "n11": self.kanal([{"sku": "C", "satis_fiyati": 500, "satista": False}]),                              # satışta değil: dışarıda
        }
        r = analiz.fiyat_karsilastirma(self.KAT, kanallar, analiz.VARSAYILAN)
        self.assertEqual([x["sku"] for x in r], ["A"])                  # B %10 fark eşik altı, C tek kanal
        self.assertEqual((r[0]["en_dusuk_kanal"], r[0]["en_yuksek_kanal"], r[0]["fark_orani"]), ("nidazeytin", "trendyol", 0.3))
        dar = json.loads(json.dumps(analiz.VARSAYILAN))
        dar["fiyat_fark_esigi"] = 0.05
        self.assertEqual([x["sku"] for x in analiz.fiyat_karsilastirma(self.KAT, kanallar, dar)], ["A", "B"])

    def test_nidazeytin_kanal_olarak_taninir(self):
        self.assertIn("nidazeytin", analiz.KANALLAR)
        with tempfile.TemporaryDirectory() as d:
            for kanal, urun in (("nidazeytin", {"sku": "A", "baslik": "x", "satis_fiyati": 200.0, "para_birimi": "TRY", "stok": 9,
                                                "satista": True, "onayli": True, "arsivli": False}),
                                ("trendyol", {"sku": "TY-A", "baslik": "y", "satis_fiyati": 260.0, "stok": 9, "satista": True,
                                              "onayli": True, "arsivli": False})):
                os.makedirs(os.path.join(d, kanal))
                for ad, v in (("urunler.json", [urun]), ("siparisler.json", [])):
                    with open(os.path.join(d, kanal, ad), "w", encoding="utf-8") as f:
                        json.dump(v, f)
            kat = os.path.join(d, "urunler.csv")
            with open(kat, "w", encoding="utf-8") as f:
                f.write("sku,barkod,trendyol_kodu,birim_maliyet_tl,ambalaj_maliyet_tl,kdv_orani,desi,stok_adet\nA,111,TY-A,100,5,1,1,50\n")
            ayar = json.loads(json.dumps(analiz.VARSAYILAN))
            ayar["komisyon_orani"] = {"nidazeytin": 2.5, "trendyol": 18}
            ayar["kargo_tarifesi"] = {"nidazeytin": [[1, 40.0]], "trendyol": [[1, 45.0]]}
            _, ozet = analiz.calistir(os.path.join(d, "cikti"), d, kat, ayar)
        self.assertEqual(ozet["fiyat_farki_sayisi"], 1)
        self.assertEqual(ozet["fiyat_farki_buyuk"][0]["fiyatlar"], {"nidazeytin": 200.0, "trendyol": 260.0})
        self.assertEqual(set(ozet["marj_durumlari"]), {"nidazeytin", "trendyol"})


if __name__ == "__main__":
    unittest.main()
