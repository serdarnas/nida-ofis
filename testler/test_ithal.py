"""Panel dışa aktarım içe aktarıcısı testleri (ağ yok, geçici dizin).

python -m unittest discover -s testler -v
"""
import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from baglayicilar import ithal as i  # noqa: E402
from baglayicilar import temel  # noqa: E402

SIPARIS_CSV = (
    "Sipariş No;Sipariş Tarihi;Durum;Stok Kodu;Ürün Adı;Adet;Birim Fiyat;Toplam;Müşteri Adı;Teslimat Adresi;Telefon\n"
    "PT1;20.11.2026;Teslim Edildi;NZ-YAG-EH-1L;Yağ 1L;2;125,50;251,00;GIZLI AD;GIZLI ADRES;GIZLI TEL\n"
    "PT1;20.11.2026;Teslim Edildi;NZ-ZEY-CY-1KG;Çizik Yeşil 1kg;1;1.234,56;1.234,56;GIZLI AD;GIZLI ADRES;GIZLI TEL\n"
    "PT2;21.11.2026;İptal Edildi;NZ-YAG-EH-1L;Yağ 1L;1;125,50;125,50;GIZLI AD;GIZLI ADRES;GIZLI TEL\n"
)
URUN_CSV = (
    "Stok Kodu;Barkod;Ürün Adı;Stok;Satış Fiyatı;Durum\n"
    "NZ-YAG-EH-1L;869001;Yağ 1L;4;125,50;Yayında\n"
    "YENI-1;869002;Yeni;40;99,00;Reddedildi\n"
)


def xlsx_uret(satirlar):
    """Minimal xlsx: shared strings kullanan tek sayfa."""
    metinler, xml_satirlar = [], []
    for r, satir in enumerate(satirlar, 1):
        hucreler = []
        for c, v in enumerate(satir):
            ref = f"{chr(65 + c)}{r}"
            if isinstance(v, (int, float)):
                hucreler.append(f'<c r="{ref}"><v>{v}</v></c>')
            else:
                metinler.append(str(v))
                hucreler.append(f'<c r="{ref}" t="s"><v>{len(metinler) - 1}</v></c>')
        xml_satirlar.append(f'<row r="{r}">{"".join(hucreler)}</row>')
    ns = 'xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"'
    tampon = io.BytesIO()
    with zipfile.ZipFile(tampon, "w") as z:
        z.writestr("xl/sharedStrings.xml", f'<sst {ns}>' + "".join(f"<si><t>{m}</t></si>" for m in metinler) + "</sst>")
        z.writestr("xl/worksheets/sheet1.xml", f'<worksheet {ns}><sheetData>{"".join(xml_satirlar)}</sheetData></worksheet>')
    return tampon.getvalue()


class IthalTesti(unittest.TestCase):
    def setUp(self):
        self.gecici = tempfile.TemporaryDirectory()
        self.girdi = self.gecici.name
        os.makedirs(os.path.join(self.girdi, "pttavm"))
        p = mock.patch.object(i, "GIRDI_KOK", self.girdi)
        p.start()
        self.addCleanup(p.stop)
        self.addCleanup(self.gecici.cleanup)

    def yaz(self, ad, icerik, kodlama="utf-8-sig"):
        yol = os.path.join(self.girdi, "pttavm", ad)
        with open(yol, "wb") as f:
            f.write(icerik if isinstance(icerik, bytes) else icerik.encode(kodlama))
        return yol

    def test_normalize_ve_sayi(self):
        self.assertEqual(i.normalize("  Sipariş  NO: "), "siparis no")
        self.assertEqual(i.normalize("ÜRÜN ADI"), "urun adi")
        for ham, beklenen in (("1.234,56", 1234.56), ("1234,56", 1234.56), ("1,234.56", 1234.56),
                              ("125,50 TL", 125.5), ("₺12", 12.0), ("1.234", 1234.0), ("12.5", 12.5),
                              ("", 0.0), ("abc", 0.0), (7, 7.0)):
            self.assertEqual(i.tr_sayi(ham), beklenen, ham)

    def test_siparis_gruplama_pii_ve_durum(self):
        self.yaz("siparisler.csv", SIPARIS_CSV)
        sonuc = i.siparisleri_oku("pttavm")
        self.assertEqual([s["siparis_no"] for s in sonuc], ["PT1", "PT2"])
        self.assertNotIn("GIZLI", json.dumps(sonuc, ensure_ascii=False))
        pt1 = sonuc[0]
        self.assertEqual(len(pt1["satirlar"]), 2)
        self.assertEqual(pt1["odenen_tutar"], 251.0 + 1234.56)
        self.assertEqual(pt1["satirlar"][0]["adet"], 2)
        self.assertTrue(i.iptal_mi(sonuc[1]["durum"]))

    def test_cp1254_kodlamasi_ve_virgul_ayraci(self):
        icerik = SIPARIS_CSV.replace(";", ",").replace("125,50", '"125,50"').replace("251,00", '"251,00"') \
            .replace("1.234,56", '"1.234,56"').encode("cp1254")
        self.yaz("siparisler.csv", icerik)
        sonuc = i.siparisleri_oku("pttavm")
        self.assertEqual(len(sonuc), 2)
        self.assertEqual(sonuc[0]["satirlar"][0]["urun"], "Yağ 1L")

    def test_xlsx_okunur(self):
        self.yaz("urunler.xlsx", xlsx_uret([["Stok Kodu", "Ürün Adı", "Stok", "Satış Fiyatı"],
                                            ["NZ-YAG-EH-1L", "Yağ 1L", 4, 125.5]]))
        u = i.urunleri_oku("pttavm")
        self.assertEqual((u[0]["sku"], u[0]["stok"], u[0]["satis_fiyati"]), ("NZ-YAG-EH-1L", 4, 125.5))

    def test_urun_durumlari(self):
        self.yaz("urunler.csv", URUN_CSV)
        u = i.urunleri_oku("pttavm")
        self.assertTrue(u[0]["onayli"] and u[0]["satista"])
        self.assertFalse(u[1]["onayli"])

    def test_ozet_ve_dosya_tarihleri(self):
        self.yaz("siparisler.csv", SIPARIS_CSV)
        self.yaz("urunler.csv", URUN_CSV)
        katalog = {"NZ-YAG-EH-1L": {"sku": "NZ-YAG-EH-1L", "birim_maliyet_tl": ""}}
        with tempfile.TemporaryDirectory() as cikti:
            yazilan, hatalar = i.calistir("pttavm", dizin=cikti, katalog=katalog)
            self.assertEqual(hatalar, {})
            with open(os.path.join(cikti, "ozet.json"), encoding="utf-8") as f:
                o = json.load(f)
        self.assertEqual((o["siparis_paketi"], o["gecerli_paket"], o["iptal_paket"]), (2, 1, 1))
        self.assertEqual(o["gecerli_ciro_tl"], 1485.56)
        self.assertIsNone(o["bekleyen_soru"])
        self.assertEqual([x["sku"] for x in o["dusuk_stok"]], ["NZ-YAG-EH-1L"])
        self.assertEqual(o["onaysiz_urun"], ["YENI-1"])
        self.assertTrue(o["dosya_tarihleri"]["siparisler"].startswith("20"))
        self.assertIn("kaynak", o["desteklenmeyen"])

    def test_dosya_yoksa_kismi_sonuc(self):
        self.yaz("urunler.csv", URUN_CSV)
        with tempfile.TemporaryDirectory() as cikti:
            yazilan, hatalar = i.calistir("pttavm", dizin=cikti, katalog={})
            self.assertEqual(list(hatalar), ["siparis"])
            self.assertIn("dosya yok", hatalar["siparis"])
            with open(os.path.join(cikti, "ozet.json"), encoding="utf-8") as f:
                self.assertIn("UYARI", json.load(f)["not"])

    def test_eslesmeyen_sutun_baslik_listesiyle_hata_verir_degersiz(self):
        self.yaz("siparisler.csv", "Kod;Miktar;Fiyat\nA1;2;10\n")
        with self.assertRaises(temel.BaglayiciHatasi) as cm:
            i.siparisleri_oku("pttavm")
        mesaj = str(cm.exception)
        self.assertIn("siparis_no", mesaj)
        self.assertIn("Kod", mesaj)
        self.assertIn("eslesme.json", mesaj)
        self.assertNotIn("A1", mesaj)  # hücre değeri sızmaz

    def test_ozel_eslesme_dosyasi(self):
        self.yaz("siparisler.csv", "Kod;Miktar;Fiyat;Stok Kodu\nA1;2;10;SKU1\n")
        with open(os.path.join(self.girdi, "pttavm.eslesme.json"), "w", encoding="utf-8") as f:
            json.dump({"siparis": {"siparis_no": "Kod"}}, f)
        s = i.siparisleri_oku("pttavm")
        self.assertEqual((s[0]["siparis_no"], s[0]["odenen_tutar"]), ("A1", 20.0))

    def test_sema_degersiz(self):
        self.yaz("siparisler.csv", SIPARIS_CSV)
        tampon = io.StringIO()
        with mock.patch("sys.stdout", tampon):
            i.sema_goster("pttavm")
        cikti = tampon.getvalue()
        self.assertIn("Sipariş No", cikti)
        self.assertNotIn("GIZLI", cikti)
        self.assertNotIn("PT1", cikti)

    def test_bozuk_xlsx_hata(self):
        self.yaz("urunler.xlsx", b"bu zip degil")
        with self.assertRaises(temel.BaglayiciHatasi):
            i.urunleri_oku("pttavm")


    def test_temu_ingilizce_baslik_ve_xlsx(self):
        os.makedirs(os.path.join(self.girdi, "temu"))
        sip = xlsx_uret([
            ["Order Number", "Order Time", "Order Status", "SKU Contribution", "Product Name", "Quantity",
             "Base Price", "Recipient Name", "Ship Address", "Phone"],
            ["PO-1", "2026-11-20", "Shipped", "NZ-YAG-EH-1L", "Olive Oil 1L", 2, 12.5, "GIZLI", "GIZLI", "GIZLI"],
            ["PO-2", "2026-11-21", "Canceled", "NZ-ZEY-CY-1KG", "Green Olives", 1, 8, "GIZLI", "GIZLI", "GIZLI"]])
        urn = xlsx_uret([["Seller SKU", "SKU ID", "Product Name", "Inventory", "Price"],
                         ["NZ-YAG-EH-1L", "7001", "Olive Oil 1L", 3, 12.5]])
        for ad, veri in (("siparisler.xlsx", sip), ("urunler.xlsx", urn)):
            with open(os.path.join(self.girdi, "temu", ad), "wb") as f:
                f.write(veri)
        with tempfile.TemporaryDirectory() as cikti:
            yazilan, hatalar = i.calistir("temu", dizin=cikti, katalog={})
            self.assertEqual(hatalar, {})
            with open(os.path.join(cikti, "siparisler.json"), encoding="utf-8") as f:
                ham = f.read()
            with open(os.path.join(cikti, "ozet.json"), encoding="utf-8") as f:
                o = json.load(f)
        self.assertNotIn("GIZLI", ham)
        self.assertEqual((o["siparis_paketi"], o["gecerli_paket"], o["iptal_paket"]), (2, 1, 1))
        self.assertEqual(o["gecerli_ciro_tl"], 25.0)
        self.assertTrue(o["para_birimi_dogrulanmadi"])
        self.assertIn("TL olduğu doğrulanmadı", o["not"])
        self.assertEqual([x["sku"] for x in o["dusuk_stok"]], ["NZ-YAG-EH-1L"])

    def test_akilliesnaf_kanali_ayni_yolla_calisir(self):
        os.makedirs(os.path.join(self.girdi, "akilliesnaf"))
        for ad, icerik in (("siparisler.csv", SIPARIS_CSV), ("urunler.csv", URUN_CSV)):
            with open(os.path.join(self.girdi, "akilliesnaf", ad), "wb") as f:
                f.write(icerik.encode("utf-8-sig"))
        with tempfile.TemporaryDirectory() as cikti:
            yazilan, hatalar = i.calistir("akilliesnaf", dizin=cikti, katalog={})
            self.assertEqual(hatalar, {})
            with open(os.path.join(cikti, "ozet.json"), encoding="utf-8") as f:
                o = json.load(f)
        self.assertEqual((o["siparis_paketi"], o["gecerli_paket"], o["iptal_paket"]), (2, 1, 1))
        self.assertNotIn("para_birimi_dogrulanmadi", o)  # yalnız Temu için

    def test_bilinmeyen_kanal(self):
        with self.assertRaises(temel.BaglayiciHatasi):
            i.calistir("yok")


if __name__ == "__main__":
    unittest.main()
