"""API bağlantıları testleri: yaz-yalnız anahtarlar, .env güvenli yazma, sır sızma yok, bağlantı testi sondası, API. Gerçek anahtar/ağ yok.

python -m unittest discover -s testler -v
"""
import json
import os
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from http.server import ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import baglantilar as b  # noqa: E402

SIR1, SIR2 = "SUPER-GIZLI-SECRET-AAAAAA", "SUPER-GIZLI-KEY-BBBBBB"
UUID = "12345678-1234-1234-1234-123456789abc"
ENV = "# Benim notlarım\nEVREN_API_KEY=baska-servis-anahtari\nOFIS_PAROLA=parola-12345678\n\nTRENDYOL_API_KEY=eski-deger\n"


class Temel(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.kok = self.t.name
        self.env = os.path.join(self.kok, ".env")
        self.ortam = {}

    def env_yaz(self, icerik=ENV):
        with open(self.env, "w", encoding="utf-8", newline="") as f:
            f.write(icerik)

    def env_oku(self):
        with open(self.env, encoding="utf-8") as f:
            return f.read()

    def yaz(self, degerler, sil=(), **k):
        return b.yaz(degerler, sil, kok=self.kok, ortam=self.ortam, **k)


class DurumTesti(Temel):
    def test_yalniz_dolu_bos_ve_hazir(self):
        self.ortam.update({"TRENDYOL_SATICI_ID": "123", "TRENDYOL_API_KEY": SIR1, "TRENDYOL_API_SECRET": SIR2, "N11_API_KEY": "x"})
        d = b.durum(self.ortam)
        k = {x["kanal"]: x for x in d["kanallar"]}
        self.assertEqual((k["trendyol"]["hazir"], k["n11"]["hazir"], k["amazon"]["hazir"]), (True, False, False))
        dolu = {a["anahtar"]: a["dolu"] for a in k["trendyol"]["alanlar"]}
        self.assertEqual(dolu, {"TRENDYOL_SATICI_ID": True, "TRENDYOL_API_KEY": True, "TRENDYOL_API_SECRET": True})
        dump = json.dumps(d, ensure_ascii=False)
        for sir in (SIR1, SIR2, "123"):
            self.assertNotIn(f'"{sir}"', dump)
        self.assertNotIn(SIR1, dump)
        self.assertTrue(all(set(a) == {"anahtar", "etiket", "gizli", "zorunlu", "dolu"} for kk in d["kanallar"] for a in kk["alanlar"]))   # değer alanı yok

    def test_amazon_pazar_yeri_istege_bagli(self):
        self.ortam.update({"AMAZON_SP_CLIENT_ID": "a", "AMAZON_SP_CLIENT_SECRET": "b", "AMAZON_SP_REFRESH_TOKEN": "c", "AMAZON_TR_SELLER_ID": "d"})
        self.assertTrue({x["kanal"]: x for x in b.durum(self.ortam)["kanallar"]}["amazon"]["hazir"])

    def test_tanimlar_zamanlayici_ve_baglayicilarla_tutarli(self):
        import zamanlayici
        for kanal, anahtarlar in zamanlayici.API_KANALLARI.items():
            zorunlu = {a["anahtar"] for a in b.KANALLAR[kanal]["alanlar"] if a["zorunlu"]}
            self.assertEqual(zorunlu, set(anahtarlar), kanal)                       # zamanlayıcının beklediği anahtarlar = formdaki zorunlu alanlar
        self.assertEqual(set(b.KANALLAR), set(b.SONDALAR))


class YazTesti(Temel):
    def test_yeni_dosya_ekleme_ve_ortam(self):
        d = self.yaz({"TRENDYOL_SATICI_ID": "12345", "TRENDYOL_API_KEY": SIR1, "TRENDYOL_API_SECRET": SIR2})
        self.assertEqual(self.env_oku().splitlines(), ["# --- Bağlantılar sayfasından eklendi ---", "TRENDYOL_SATICI_ID=12345", f"TRENDYOL_API_KEY={SIR1}", f"TRENDYOL_API_SECRET={SIR2}"])
        self.assertEqual(self.ortam["TRENDYOL_API_KEY"], SIR1)                       # sunucu yeniden başlamadan kullanılabilir
        self.assertTrue({x["kanal"]: x for x in d["kanallar"]}["trendyol"]["hazir"])
        self.assertNotIn(SIR1, json.dumps(d))                                         # yanıt değer içermez
        self.assertEqual([f for f in os.listdir(self.kok) if f != ".env"], [])        # yedek/geçici kopya bırakılmaz

    def test_mevcut_dosyayi_korur_degistirir_ekler(self):
        self.env_yaz()
        self.yaz({"TRENDYOL_API_KEY": SIR1, "N11_API_KEY": SIR2})
        satirlar = self.env_oku().splitlines()
        self.assertEqual(satirlar[:4], ["# Benim notlarım", "EVREN_API_KEY=baska-servis-anahtari", "OFIS_PAROLA=parola-12345678", ""])    # başkasının satırları aynen
        self.assertEqual(satirlar[4], f"TRENDYOL_API_KEY={SIR1}")                     # yerinde değişti
        self.assertEqual(satirlar[-1], f"N11_API_KEY={SIR2}")
        self.assertEqual(self.env_oku().count("TRENDYOL_API_KEY"), 1)
        self.yaz({"N11_API_KEY": "yeni"})
        self.assertEqual(self.env_oku().count("Bağlantılar sayfasından"), 1)          # başlık tekrarlanmaz

    def test_bos_deger_degistirmez_ve_dosya_olusmaz(self):
        self.yaz({"TRENDYOL_API_KEY": "", "TRENDYOL_API_SECRET": "   "})
        self.assertFalse(os.path.exists(self.env))
        self.env_yaz()
        once = self.env_oku()
        self.yaz({"TRENDYOL_API_KEY": ""})
        self.assertEqual(self.env_oku(), once)

    def test_yinelenen_ve_export_satirlari_birlesir(self):
        self.env_yaz("export N11_API_KEY=a\nA=1\nN11_API_KEY=b\n")
        self.yaz({"N11_API_KEY": "yeni"})
        self.assertEqual(self.env_oku().splitlines(), ["N11_API_KEY=yeni", "A=1"])

    def test_sil(self):
        self.env_yaz(ENV + f"OZON_API_KEY={SIR1}\nOZON_CLIENT_ID=99\n")
        self.ortam.update({"OZON_API_KEY": SIR1, "OZON_CLIENT_ID": "99"})
        d = self.yaz({}, ["OZON_API_KEY", "OZON_CLIENT_ID"])
        self.assertNotIn("OZON", self.env_oku())
        self.assertIn("EVREN_API_KEY=baska-servis-anahtari", self.env_oku())
        self.assertEqual(self.ortam, {})
        self.assertFalse({x["kanal"]: x for x in d["kanallar"]}["ozon"]["hazir"])

    def test_dogrulama_ve_hicbir_sey_yazilmaz(self):
        self.env_yaz()
        once = self.env_oku()
        for kotu, parca in (({"BILINMEYEN": "x"}, "izin verilen"), ({"EVREN_API_KEY": "x"}, "izin verilen"), ({"TRENDYOL_API_KEY": "a\nEVIL=1"}, "satır sonu"),
                            ({"TRENDYOL_API_KEY": "a\rb"}, "satır sonu"), ({"TRENDYOL_API_KEY": "a\x00b"}, "kontrol karakteri"), ({"TRENDYOL_API_KEY": '"tirnakli"'}, "tırnak"),
                            ({"TRENDYOL_API_KEY": "'x"}, "tırnak"), ({"TRENDYOL_API_KEY": "x" * 2001}, "en çok"), ({"TRENDYOL_API_KEY": 5}, "metin olmalı"),
                            ({"TRENDYOL_SATICI_ID": "12a"}, "rakam"), ({"HEPSIBURADA_MERCHANT_ID": "uuid-degil"}, "UUID"),
                            ({"N11_API_KEY": SIR1, "TRENDYOL_SATICI_ID": "abc"}, "rakam"),                     # ilk geçerli, ikinci geçersiz: hiçbiri yazılmaz
                            ({f"N11_API_KEY{i}": "x" for i in range(13)}, "en çok 12")):
            with self.assertRaises(b.BaglantiHatasi, msg=str(kotu)[:40]) as cm:
                self.yaz(kotu)
            self.assertIn(parca, str(cm.exception))
            self.assertNotIn(SIR1, str(cm.exception))                                    # hata mesajı değeri yazmaz
            self.assertEqual(self.env_oku(), once)
        with self.assertRaises(b.BaglantiHatasi):
            self.yaz({}, ["EVREN_API_KEY"])                                              # beyaz liste dışı silinemez
        with self.assertRaises(b.BaglantiHatasi):
            self.yaz("x")
        self.assertEqual((self.env_oku(), self.ortam), (once, {}))

    def test_gecerli_biçimler(self):
        self.yaz({"HEPSIBURADA_MERCHANT_ID": UUID, "TRENDYOL_SATICI_ID": "  777  ", "N11_API_KEY": "a#b=c d"})
        s = self.env_oku()
        self.assertIn(f"HEPSIBURADA_MERCHANT_ID={UUID}", s)
        self.assertIn("TRENDYOL_SATICI_ID=777", s)                                       # baş/son boşluk temizlenir
        self.assertIn("N11_API_KEY=a#b=c d", s)

    def test_ag_acik_sunucuda_reddedilir(self):
        with self.assertRaises(b.BaglantiHatasi) as cm:
            self.yaz({"N11_API_KEY": SIR1}, loopback=False)
        self.assertIn("ağa açık", str(cm.exception))
        self.assertFalse(os.path.exists(self.env))

    def test_ortak_dotenv_yukleyici_yazilan_dosyayi_okur(self):
        import ortak
        self.yaz({"TRENDYOL_API_KEY": "abc#def", "N11_API_KEY": "x y"})
        yedek_env, yedek_kok = dict(os.environ), ortak.KOK
        try:
            for k in ("TRENDYOL_API_KEY", "N11_API_KEY"):
                os.environ.pop(k, None)
            ortak.KOK = self.kok
            ortak.dotenv_yukle()
            self.assertEqual((os.environ.get("TRENDYOL_API_KEY"), os.environ.get("N11_API_KEY")), ("abc#def", "x y"))
        finally:
            ortak.KOK = yedek_kok
            os.environ.clear()
            os.environ.update(yedek_env)


def ok_yanit(url, basliklar, govde=None):
    return 200, json.dumps({"access_token": "t", "expires_in": 3600, "content": [], "items": [], "data": [], "payload": {"Orders": []}, "result": {"items": []}}).encode()


class TestSondasi(Temel):
    def hazirla(self, kanal):
        for a in b.KANALLAR[kanal]["alanlar"]:
            if a["zorunlu"]:
                self.ortam[a["anahtar"]] = {"rakam": "123", "uuid": UUID}.get(a["bicim"], SIR1)

    def calistir(self, kanal, http):
        return b.test(kanal, self.ortam, http_al=http, uyku=lambda s: None)

    def test_tum_kanallar_tamam(self):
        for kanal in b.KANALLAR:
            self.hazirla(kanal)
            r = self.calistir(kanal, ok_yanit)
            self.assertEqual((r["durum"], r["kanal"]), ("tamam", kanal), kanal)

    def test_hata_siniflari(self):
        self.hazirla("trendyol")
        for kod, beklenen in ((401, "kimlik_hatasi"), (403, "kimlik_hatasi"), (404, "uc_bulunamadi"), (410, "uc_bulunamadi"), (400, "uc_bulunamadi"), (500, "hata"), (0, "baglanti_hatasi")):
            def http(url, bas, govde=None, kod=kod):
                if kod == 0:
                    raise urllib.error.URLError("ag yok")
                raise urllib.error.HTTPError(url, kod, "x", {}, None)
            r = self.calistir("trendyol", http)
            self.assertEqual(r["durum"], beklenen, kod)
            self.assertNotIn(SIR1, r["mesaj"])

    def test_anahtar_eksikse_ag_istegi_yok(self):
        self.ortam["TRENDYOL_API_KEY"] = SIR1
        cagri = []
        r = self.calistir("trendyol", lambda *a, **k: cagri.append(1))
        self.assertEqual((r["durum"], cagri), ("anahtar_eksik", []))
        self.assertIn("Satıcı ID", r["mesaj"])
        self.assertIn("API Secret", r["mesaj"])

    def test_beklenmeyen_hata_mesajindan_sir_silinir(self):
        self.hazirla("trendyol")
        def http(url, bas, govde=None):
            raise RuntimeError(f"patladı: {SIR1} ve {SIR2}")
        r = self.calistir("trendyol", http)
        self.assertEqual(r["durum"], "hata")
        self.assertNotIn(SIR1, r["mesaj"])
        self.assertIn("***", r["mesaj"])

    def test_bilinmeyen_kanal_ve_salt_okuma(self):
        with self.assertRaises(b.BaglantiHatasi):
            b.test("yok", self.ortam)
        self.hazirla("ozon")
        gorulen = []
        def http(url, bas, govde=None):
            gorulen.append((url, govde))
            return ok_yanit(url, bas, govde)
        self.calistir("ozon", http)
        self.assertEqual([u for u, _ in gorulen], ["https://api-seller.ozon.ru/v3/product/list"])   # yalnız izinli okuma sorgusu, tek istek
        self.assertEqual(json.loads(gorulen[0][1])["limit"], 1)


class CekTesti(Temel):
    def hazirla(self):
        for a in b.KANALLAR["trendyol"]["alanlar"]:
            if a["zorunlu"]:
                self.ortam[a["anahtar"]] = "123" if a["bicim"] == "rakam" else SIR1

    def test_meta_ozeti_yalniz_sayilar(self):
        self.ortam.update({"META_SAYFA_ID": "1", "META_SAYFA_ANAHTARI": SIR1})
        os.makedirs(os.path.join(self.kok, "meta"))
        with open(os.path.join(self.kok, "meta", "ozet.json"), "w", encoding="utf-8") as f:
            json.dump({"facebook": {"takipci": 10, "gonderi_sayisi": 3, "ortalama_etkilesim": 4.5, "son_gonderi_yas_gun": 2, "sessiz": False,
                                    "en_iyi": [{"metin": "GIZLI METIN"}]}}, f)
        r = b.cek("meta", self.ortam, calistir=lambda k, t, o: (0, ""), veri_kok=self.kok)
        self.assertEqual((r["durum"], r["ozet"]["sosyal"]["facebook"]["takipci"]), ("tamam", 10))
        self.assertNotIn("GIZLI METIN", json.dumps(r))

    def test_meta_reklam_ozeti_yalniz_sayilar(self):
        self.ortam.update({"META_REKLAM_HESAP_ID": "1", "META_REKLAM_ANAHTARI": SIR1})
        os.makedirs(os.path.join(self.kok, "meta_reklam"))
        with open(os.path.join(self.kok, "meta_reklam", "ozet.json"), "w", encoding="utf-8") as f:
            json.dump({"toplam": {"harcama": 90, "tiklama": 7, "satin_alma": None, "roas": None}, "kampanya_sayisi": 2, "izleme_yok": True, "para_birimleri": ["TRY"],
                       "en_cok_harcayan": [{"ad": "GIZLI KAMPANYA"}]}, f)
        r = b.cek("meta_reklam", self.ortam, calistir=lambda k, t, o: (0, ""), veri_kok=self.kok)
        self.assertEqual((r["durum"], r["ozet"]["reklam"]["harcama"], r["ozet"]["reklam"]["izleme_yok"]), ("tamam", 90, True))
        self.assertNotIn("GIZLI KAMPANYA", json.dumps(r))

    def test_anahtar_eksik_calistirmaz(self):
        cagri = []
        r = b.cek("trendyol", self.ortam, calistir=lambda *a: cagri.append(1), veri_kok=self.kok)
        self.assertEqual((r["durum"], cagri), ("anahtar_eksik", []))

    def test_basarili_yalniz_sayilar(self):
        self.hazirla()
        os.makedirs(os.path.join(self.kok, "trendyol"))
        with open(os.path.join(self.kok, "trendyol", "ozet.json"), "w", encoding="utf-8") as f:
            json.dump({"siparis_paketi": 5, "gecerli_paket": 4, "iptal_paket": 1, "iade_paket": 0, "gecerli_ciro_tl": 99.5, "bekleyen_soru": 2,
                       "onaysiz_urun": ["a"], "dusuk_stok": [{"sku": "x"}, {"sku": "y"}], "en_cok_satanlar": [{"sku": "gizli"}]}, f)
        r = b.cek("trendyol", self.ortam, calistir=lambda k, t, o: (0, ""), veri_kok=self.kok)
        self.assertEqual((r["durum"], r["ozet"]["gecerli_paket"], r["ozet"]["dusuk_stok"], r["ozet"]["urun_sorunlu"]), ("tamam", 4, 2, 1))
        self.assertNotIn("en_cok_satanlar", r["ozet"])

    def test_hata_sirri_sizdirmaz(self):
        self.hazirla()
        r = b.cek("trendyol", self.ortam, calistir=lambda k, t, o: (1, f"patladi {SIR1}"), veri_kok=self.kok)
        self.assertEqual(r["durum"], "hata")
        self.assertNotIn(SIR1, r["mesaj"])

    def test_ozet_yoksa_hata_ve_bilinmeyen_kanal(self):
        self.hazirla()
        self.assertEqual(b.cek("trendyol", self.ortam, calistir=lambda k, t, o: (0, ""), veri_kok=self.kok)["durum"], "hata")
        with self.assertRaises(b.BaglantiHatasi):
            b.cek("yok", self.ortam)


class ApiTesti(Temel):
    def setUp(self):
        super().setUp()
        import sunucu
        self.sunucu_mod = sunucu

        class Sessiz(sunucu.Isleyici):
            def log_message(self, *a):
                pass

        for p in (mock.patch.object(b, "KOK", self.kok), mock.patch.object(b, "ENV_KOK", self.kok), mock.patch.dict(os.environ)):
            p.start()
            self.addCleanup(p.stop)
        for k in list(os.environ):
            if k in b.IZINLI_ANAHTARLAR:
                del os.environ[k]
        self.s = ThreadingHTTPServer(("127.0.0.1", 0), Sessiz)
        self.s.daemon_threads = True
        threading.Thread(target=self.s.serve_forever, daemon=True).start()
        self.addCleanup(self.s.server_close)
        self.addCleanup(self.s.shutdown)
        self.taban = f"http://127.0.0.1:{self.s.server_address[1]}"

    def istek(self, yol, govde=None, basliklar=None):
        veri = json.dumps(govde).encode() if govde is not None else None
        r = urllib.request.Request(self.taban + yol, data=veri, headers={**({"Content-Type": "application/json"} if veri else {}), **(basliklar or {})})
        try:
            with urllib.request.urlopen(r) as y:
                ham = y.read().decode("utf-8")
                return y.status, (json.loads(ham) if "json" in y.headers.get("Content-Type", "") else ham), ham
        except urllib.error.HTTPError as e:
            ham = e.read().decode("utf-8")
            return e.code, json.loads(ham), ham

    def test_akis_ve_sir_sizmaz(self):
        kod, j, ham = self.istek("/api/baglantilar")
        self.assertEqual((kod, {x["kanal"]: x["hazir"] for x in j["kanallar"]}["trendyol"]), (200, False))
        kod, j, ham = self.istek("/api/baglantilar", {"degerler": {"TRENDYOL_SATICI_ID": "12345", "TRENDYOL_API_KEY": SIR1, "TRENDYOL_API_SECRET": SIR2}})
        self.assertEqual(kod, 200)
        self.assertTrue({x["kanal"]: x["hazir"] for x in j["kanallar"]}["trendyol"])
        self.assertNotIn(SIR1, ham)
        self.assertNotIn(SIR2, ham)
        self.assertIn(f"TRENDYOL_API_KEY={SIR1}", self.env_oku())                        # yalnız dosyada
        self.assertNotIn(SIR1, self.istek("/api/baglantilar")[2])                         # tekrar sorgulayınca da yok
        kod, j, ham = self.istek("/api/baglantilar", {"degerler": {}, "sil": ["TRENDYOL_API_KEY"]})
        self.assertFalse({x["kanal"]: x["hazir"] for x in j["kanallar"]}["trendyol"])

    def test_hatalar_deger_yansitmaz(self):
        for govde in ({"degerler": {"TRENDYOL_API_KEY": SIR1 + "\nEVIL=1"}}, {"degerler": {"EVIL_KEY": SIR1}}, {"degerler": {"TRENDYOL_SATICI_ID": SIR1}}, {"degerler": "x"}):
            kod, j, ham = self.istek("/api/baglantilar", govde)
            self.assertEqual(kod, 422)
            self.assertNotIn(SIR1, ham)
        self.assertFalse(os.path.exists(self.env))

    def test_test_ucu(self):
        kod, j, _ = self.istek("/api/baglantilar/test", {"kanal": "trendyol"})
        self.assertEqual((kod, j["durum"]), (200, "anahtar_eksik"))                      # anahtar yok: ağ isteği atılmaz
        self.assertEqual(self.istek("/api/baglantilar/test", {"kanal": "yok"})[0], 422)
        self.assertEqual(self.istek("/api/baglantilar/test", {})[0], 422)

    def test_cek_ucu_anahtar_yokken_calismaz(self):
        kod, j, _ = self.istek("/api/baglantilar/cek", {"kanal": "n11"})
        self.assertEqual((kod, j["durum"]), (200, "anahtar_eksik"))
        self.assertEqual(self.istek("/api/baglantilar/cek", {"kanal": "yok"})[0], 422)

    def test_ag_acik_sunucuda_yazilamaz(self):
        with mock.patch.object(self.sunucu_mod, "HOST", "0.0.0.0"):
            kod, j, ham = self.istek("/api/baglantilar", {"degerler": {"N11_API_KEY": SIR1}})
        self.assertEqual(kod, 422)
        self.assertIn("ağa açık", j["hata"])
        self.assertNotIn(SIR1, ham)
        self.assertFalse(os.path.exists(self.env))

    def test_ag_acik_ama_parola_ve_https_varsa_yazilir(self):
        import base64
        parola = "uzun-parola-1234567"
        yetki = {"Authorization": "Basic " + base64.b64encode(f"x:{parola}".encode()).decode()}
        govde = {"degerler": {"N11_API_KEY": SIR1}}
        with mock.patch.object(self.sunucu_mod, "HOST", "0.0.0.0"), mock.patch.object(self.sunucu_mod, "PAROLA", parola):
            kod, j, ham = self.istek("/api/baglantilar", govde, {**yetki, "X-Forwarded-Proto": "http"})
            self.assertEqual(kod, 422)                                              # parola var ama https yok
            self.assertFalse(os.path.exists(self.env))
            kod, j, ham = self.istek("/api/baglantilar", govde, {**yetki, "X-Forwarded-Proto": "https"})
            self.assertEqual(kod, 200)
            self.assertNotIn(SIR1, ham)
            self.assertEqual(self.istek("/api/baglantilar", govde)[0], 401)          # parolasız hiç geçmez
        self.assertIn(f"N11_API_KEY={SIR1}", self.env_oku())

    def test_ortak_data_kok_env_yuklenir(self):
        import ortak
        with tempfile.TemporaryDirectory() as t:
            with open(os.path.join(t, ".env"), "w", encoding="utf-8") as f:
                f.write("TEST_KALICI_ANAHTAR=abc" + chr(10) + "TEST_VAR_OLAN=yeni" + chr(10))
            with mock.patch.dict(os.environ, {"TEST_VAR_OLAN": "ortam-oncelikli"}):
                ortak.dotenv_yukle(os.path.join(t, ".env"))
                self.assertEqual((os.environ["TEST_KALICI_ANAHTAR"], os.environ["TEST_VAR_OLAN"]), ("abc", "ortam-oncelikli"))
                os.environ.pop("TEST_KALICI_ANAHTAR")

    def test_sayfa(self):
        kod, _, ham = self.istek("/baglantilar.html")
        self.assertEqual(kod, 200)
        self.assertIn("yaz-yalnızdır", ham)


if __name__ == "__main__":
    unittest.main()
