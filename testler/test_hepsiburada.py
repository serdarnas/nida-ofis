"""Hepsiburada bağlayıcısı birim testleri: gerçek ağ/kimlik yok, sahte API.

python -m unittest discover -s testler -v
"""
import base64
import json
import os
import sys
import tempfile
import unittest
import urllib.error

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from baglayicilar import hepsiburada as h  # noqa: E402
from baglayicilar import temel  # noqa: E402

MAGAZA = "12345678-1234-1234-1234-123456789abc"


def sahte_api(siparis_sayfa_boyutu=2, toplam_siparis=3):
    cagrilar = []

    def siparis(offset):
        kalan = max(0, toplam_siparis - offset)
        kayitlar = []
        for i in range(min(h.SAYFA_BOYUTU, kalan)):
            n = offset + i
            kayitlar.append({
                "orderNumber": f"HB{n}", "packageNumber": f"P{n}", "orderDate": "2026-11-20T10:00:00",
                "status": "Delivered" if n == 0 else ("CancelledByMerchant" if n == 1 else "Shipped"),
                "totalPrice": {"amount": 250.0, "currency": "TRY"},
                "customerName": "GIZLI", "shippingAddress": {"address": "GIZLI"}, "phoneNumber": "GIZLI",
                "items": [{"merchantSku": "NZ-YAG-EH-1L", "hepsiburadaSku": "HBSKU1", "productName": "Yağ 1L",
                           "quantity": 2, "unitPrice": {"amount": 125.0}, "totalPrice": {"amount": 250.0},
                           "commission": {"amount": 40.0}}]})
        return {"totalCount": toplam_siparis, "items": kayitlar}

    def http_al(url, basliklar):
        cagrilar.append((url, basliklar))
        offset = int(url.split("offset=")[1].split("&")[0]) if "offset=" in url else 0
        if "/orders/merchantid/" in url:
            return 200, json.dumps(siparis(offset)).encode()
        if "/listings/merchantid/" in url:
            return 200, json.dumps({"totalCount": 2, "listings": [
                {"merchantSku": "NZ-YAG-EH-1L", "hepsiburadaSku": "HBSKU1", "price": 125.0, "availableStock": 4,
                 "isSalable": True, "commissionRate": 18, "dispatchTime": 2},
                {"merchantSku": "YENI-1", "hepsiburadaSku": "HBSKU2", "price": 99.0, "availableStock": 40,
                 "isSalable": False, "isSuspended": True}]}).encode()
        if "/issues" in url:
            return 200, json.dumps({"data": {"items": [
                {"id": 9, "createdAt": "2026-11-29", "productName": "Yağ", "text": "Asit oranı?",
                 "status": "open", "userName": "GIZLI"}]}}).encode()
        return 404, b""

    return http_al, cagrilar


class HepsiburadaTesti(unittest.TestCase):
    def istemci(self, http_al):
        return h.Istemci(MAGAZA, "servis-sir", "gelistirici", http_al=http_al, uyku=lambda s: None)

    def test_kimlik_basligi_ve_user_agent(self):
        http_al, cagrilar = sahte_api()
        self.istemci(http_al).al(h.URL_LISTELEME, {"offset": 0, "limit": 1}, "listeleme")
        _, b = cagrilar[0]
        self.assertEqual(b["Authorization"], "Basic " + base64.b64encode(f"{MAGAZA}:servis-sir".encode()).decode())
        self.assertEqual(b["User-Agent"], "gelistirici")
        self.assertTrue(cagrilar[0][0].startswith(f"https://listing-external.hepsiburada.com/listings/merchantid/{MAGAZA}?"))

    def test_baska_host_reddedilir(self):
        ist = self.istemci(lambda u, b: (200, b"{}"))
        with self.assertRaises(temel.BaglayiciHatasi):
            ist.al_url("https://evil.example.com/x", {}, "x")
        with self.assertRaises(temel.BaglayiciHatasi):
            ist.al_url("http://oms-external.hepsiburada.com/x", {}, "x")  # https değil

    def test_offset_sayfalama(self):
        http_al, cagrilar = sahte_api(toplam_siparis=120)
        sonuc = h.siparisleri_cek(self.istemci(http_al), gun=7)
        self.assertEqual(len(sonuc), 120)  # 50 + 50 + 20
        self.assertEqual(len(cagrilar), 3)

    def test_pii_cikmaz_ve_para_nesnesi_okunur(self):
        http_al, _ = sahte_api()
        sonuc = h.siparisleri_cek(self.istemci(http_al), gun=7)
        self.assertNotIn("GIZLI", json.dumps(sonuc, ensure_ascii=False))
        self.assertNotIn("GIZLI", json.dumps(h.sorulari_cek(self.istemci(http_al)), ensure_ascii=False))
        self.assertEqual(sonuc[0]["odenen_tutar"], 250.0)
        self.assertEqual(sonuc[0]["satirlar"][0]["adet"], 2)
        self.assertEqual(sonuc[0]["satirlar"][0]["komisyon"], 40.0)

    def test_ic_ice_liste_yaniti(self):
        self.assertEqual(h.liste_cikar({"data": {"items": [1, 2]}}), [1, 2])
        self.assertEqual(h.liste_cikar([3]), [3])
        self.assertEqual(h.liste_cikar({"x": 1}), [])

    def test_ozet(self):
        http_al, _ = sahte_api()
        katalog = {"NZ-YAG-EH-1L": {"sku": "NZ-YAG-EH-1L", "birim_maliyet_tl": ""}}
        with tempfile.TemporaryDirectory() as d:
            yazilan, hatalar = h.calistir(self.istemci(http_al), gun=7, dizin=d, katalog=katalog)
            self.assertEqual(hatalar, {})
            self.assertEqual(sorted(os.path.basename(y) for y in yazilan),
                             ["ozet.json", "siparisler.json", "sorular.json", "urunler.json"])
            with open(os.path.join(d, "ozet.json"), encoding="utf-8") as f:
                o = json.load(f)
        self.assertEqual((o["siparis_paketi"], o["gecerli_paket"], o["iptal_paket"]), (3, 2, 1))
        self.assertEqual(o["gecerli_ciro_tl"], 500.0)
        self.assertEqual([u["sku"] for u in o["dusuk_stok"]], ["NZ-YAG-EH-1L"])  # stok 4 <= 5
        self.assertEqual(o["onaysiz_urun"], ["YENI-1"])  # askıda
        self.assertEqual(o["bekleyen_soru"], 1)
        self.assertEqual(o["maliyeti_bos_sku"], ["NZ-YAG-EH-1L"])
        self.assertEqual(o["katalogda_olmayan_sku"], ["YENI-1"])
        self.assertEqual(o["kaynak_hatalari"], {})

    def test_bir_kaynak_dusse_digerleri_yazilir(self):
        http_al, _ = sahte_api()

        def kismi(url, b):
            if "/issues" in url:
                raise urllib.error.HTTPError(url, 404, "x", {}, None)
            return http_al(url, b)

        with tempfile.TemporaryDirectory() as d:
            yazilan, hatalar = h.calistir(self.istemci(kismi), gun=7, dizin=d, katalog={})
            self.assertEqual(list(hatalar), ["soru"])
            self.assertIn("404", hatalar["soru"])
            adlar = sorted(os.path.basename(y) for y in yazilan)
            self.assertEqual(adlar, ["ozet.json", "siparisler.json", "urunler.json"])
            with open(os.path.join(d, "ozet.json"), encoding="utf-8") as f:
                o = json.load(f)
        self.assertIn("soru", o["kaynak_hatalari"])
        self.assertIn("UYARI", o["not"])

    def test_hepsi_duserse_hata(self):
        def hep_404(url, b):
            raise urllib.error.HTTPError(url, 404, "x", {}, None)

        with tempfile.TemporaryDirectory() as d:
            with self.assertRaises(temel.BaglayiciHatasi):
                h.calistir(self.istemci(hep_404), gun=7, dizin=d, katalog={})

    def test_401_sir_sizdirmaz(self):
        def http_al(u, b):
            raise urllib.error.HTTPError(u, 401, "x", {}, None)

        ist = h.Istemci(MAGAZA, "SERVIS-SIR", "kullanici", http_al=http_al, uyku=lambda s: None)
        with self.assertRaises(temel.BaglayiciHatasi) as cm:
            ist.al(h.URL_SIPARIS, {}, "siparis")
        self.assertNotIn("SIR", str(cm.exception))
        self.assertNotIn(MAGAZA, str(cm.exception))

    def test_kimlik_dogrulama(self):
        anahtarlar = ("HEPSIBURADA_MERCHANT_ID", "HEPSIBURADA_SERVIS_ANAHTARI", "HEPSIBURADA_KULLANICI_ADI")
        eski = {k: os.environ.pop(k, None) for k in anahtarlar}
        try:
            with self.assertRaises(temel.BaglayiciHatasi) as cm:
                h.kimlik_oku()
            self.assertIn("HEPSIBURADA_KULLANICI_ADI", str(cm.exception))
            os.environ.update({"HEPSIBURADA_MERCHANT_ID": "uuid-degil", "HEPSIBURADA_SERVIS_ANAHTARI": "x",
                               "HEPSIBURADA_KULLANICI_ADI": "y"})
            with self.assertRaises(temel.BaglayiciHatasi) as cm:
                h.kimlik_oku()
            self.assertIn("UUID", str(cm.exception))
        finally:
            for k in anahtarlar:
                os.environ.pop(k, None)
            for k, v in eski.items():
                if v is not None:
                    os.environ[k] = v

    def test_sema_deger_icermez(self):
        s = temel.sema_cikar({"customerName": "GIZLI", "items": [{"quantity": 2, "p": {"amount": 1.5}}]})
        self.assertNotIn("GIZLI", json.dumps(s))
        self.assertEqual(s["items"][0]["quantity"], "int")


if __name__ == "__main__":
    unittest.main()
