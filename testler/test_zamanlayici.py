"""Zamanlayıcı ve kural motoru testleri (ağ yok, model yok, geçici dizin).

python -m unittest discover -s testler -v
"""
import json
import os
import sys
import tempfile
import time
import unittest
from datetime import datetime, timedelta

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
import ortak  # noqa: E402
import zamanlayici as z  # noqa: E402

SIMDI = datetime(2026, 12, 1, 8, 5)


def ayar(**ek):
    a = z._birlestir(z.VARSAYILAN, {"etkin": True, "takvim": []})
    return z._birlestir(a, ek)


class KuralTesti(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.kok = self.t.name
        self.addCleanup(self.t.cleanup)

    def yaz(self, yol, veri):
        p = os.path.join(self.kok, *yol.split("/"))
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            json.dump(veri, f)
        return p

    def ozet(self, kanal, **ek):
        o = {"olusturma": SIMDI.isoformat(), "siparis_paketi": 40, "iptal_paket": 1, "iptal_orani": 0.025,
             "gecerli_ciro_tl": 1000.0, "dusuk_stok": [], "onaysiz_urun": [], "bekleyen_soru": 0,
             "kaynak_hatalari": {}}
        o.update(ek)
        self.yaz(f"{kanal}/ozet.json", o)

    def test_saglikli_veri_bulgu_uretmez(self):
        self.ozet("trendyol")
        self.assertEqual(z.kurallari_degerlendir(ayar(), SIMDI, self.kok), [])

    def test_tum_kurallar_ve_ajan_eslesmesi(self):
        self.ozet("trendyol", dusuk_stok=[{"sku": "NZ-YAG-EH-1L", "baslik": "Yağ", "stok": 2}], iptal_orani=0.2,
                  iptal_paket=8, bekleyen_soru=3, onaysiz_urun=["YENI-1"])
        self.ozet("amazon", kaynak_hatalari={"urun": "listeleme: kimlik reddedildi (HTTP 401)"})
        self.yaz("finans/mutabakat.json", {"bankada_bulunamayan_hakedis": [
            {"kanal": "hepsiburada", "odeme_tarihi": "2026-11-21", "beklenen": 770.0}]})
        b = {x["anahtar"].split(":")[0]: x for x in z.kurallari_degerlendir(ayar(), SIMDI, self.kok)}
        self.assertEqual(b["dusuk_stok"]["ajan"], "tedarik-stok")
        self.assertEqual(b["iptal_orani"]["ajan"], "pazaryeri-tr")
        self.assertEqual(b["bekleyen_soru"]["ajan"], "iletisim-destek")
        self.assertEqual(b["onaysiz"]["ajan"], "pazaryeri-tr")
        self.assertIsNone(b["kaynak_hatasi"]["ajan"])            # hata: kullanıcıya bildirilir, model çalışmaz
        self.assertEqual(b["hakedis_eksik"]["ajan"], "finans-kontrol")
        self.assertIn("770.00", b["hakedis_eksik"]["baslik"] + b["hakedis_eksik"]["ayrinti"])
        for x in b.values():
            if x["prompt"]:
                self.assertLessEqual(len(x["prompt"]), ortak.MAKS_GIRDI)
                self.assertNotIn("TR26", x["prompt"])
        # önem sırası: yüksekler önce
        sirali = z.kurallari_degerlendir(ayar(), SIMDI, self.kok)
        self.assertEqual(sirali[0]["onem"], "yuksek")

    def test_analiz_bulgulari(self):
        self.yaz("analiz/ozet.json", {
            "zarar_edenler": [{"sku": "NZ-YAG-EH-1L", "kanal": "trendyol", "net_marj_tl": -11.3, "hedef_fiyat": 170.8},
                              {"sku": "NZ-YAG-EH-5L", "kanal": "hepsiburada", "net_marj_tl": -3.0, "hedef_fiyat": 400.0}],
            "stok_bulgulari": [{"sku": "A", "kanal": "n11", "tur": "kanal_stogu_ana_stoktan_fazla", "ana_stok": 5,
                                "kanal_stok": 9, "onem": "yuksek"},
                               {"sku": "B", "kanal": "n11", "tur": "kanalda_tukenmis_ana_stok_var", "ana_stok": 5,
                                "kanal_stok": 0, "onem": "orta"}],
            "eksik_veri": {"komisyon_bilinmeyen_kanallar": ["n11"], "kargo_tarifesi_eksik_kanallar": [],
                           "maliyet_ya_da_kdv_eksik_sku": ["X"], "ana_stok_bos_sku": []}})
        self.yaz("analiz/listeleme.json", {
            "sorunlar": [{"sku": "S1", "kanal": "trendyol", "sorunlar": ["marka_yok", "baslik_kisa"]},
                         {"sku": "S2", "kanal": "trendyol", "sorunlar": ["onaysiz"]}],
            "kapsam_bosluk": [{"sku": "S1", "eksik_kanallar": ["n11", "amazon"]}]})
        b = {x["anahtar"].split(":")[0] + ":" + x["anahtar"].split(":")[1]: x
             for x in z.kurallari_degerlendir(ayar(), SIMDI, self.kok) if ":" in x["anahtar"]}
        self.assertEqual(b["zarar:trendyol"]["ajan"], "pazaryeri-tr")
        self.assertEqual(b["zarar:hepsiburada"]["ajan"], "pazaryeri-tr")
        self.assertIn("170.8", b["zarar:trendyol"]["prompt"])
        self.assertIn("Fiyatı değiştirmezsin", b["zarar:trendyol"]["prompt"])
        st = [x for x in z.kurallari_degerlendir(ayar(), SIMDI, self.kok) if x["anahtar"].startswith("stok_tutarsiz")]
        self.assertEqual(len(st), 1)                                  # yalnız "yuksek" olan
        self.assertEqual(st[0]["ajan"], "tedarik-stok")
        self.assertEqual(b["listeleme:trendyol"]["ajan"], "pazaryeri-tr")
        self.assertNotIn("onaysiz", b["listeleme:trendyol"]["ayrinti"])   # onaysızlar ayrı kuralda
        self.assertEqual(b["kapsam:n11"]["ajan"], "pazaryeri-butik")
        self.assertEqual(b["kapsam:amazon"]["ajan"], "global-ihracat")
        ev = [x for x in z.kurallari_degerlendir(ayar(), SIMDI, self.kok) if x["anahtar"].startswith("eksik_veri")]
        self.assertEqual((len(ev), ev[0]["ajan"]), (1, None))          # eksik veri: kullanıcıya bildirilir, model yok
        self.assertIn("komisyon oranı: n11", ev[0]["ayrinti"])

    def test_fiyat_farki_bulgusu(self):
        self.yaz("analiz/ozet.json", {"fiyat_farki_sayisi": 1, "fiyat_fark_esigi": 0.15, "fiyat_farki_buyuk": [
            {"sku": "A", "fiyatlar": {"nidazeytin": 200.0, "trendyol": 260.0}, "en_dusuk_kanal": "nidazeytin",
             "en_yuksek_kanal": "trendyol", "fark_orani": 0.3}]})
        b = [x for x in z.kurallari_degerlendir(ayar(), SIMDI, self.kok) if x["anahtar"].startswith("fiyat_farki")]
        self.assertEqual((len(b), b[0]["ajan"], b[0]["onem"]), (1, "pazaryeri-butik", "orta"))
        self.assertIn("nidazeytin 200", b[0]["ayrinti"])
        self.assertIn("Fiyatı değiştirmezsin", b[0]["prompt"])

    def test_site_denetimi_bulgulari(self):
        self.yaz("nidazeytin/denetim.json", {"bulgular": [
            {"kod": "gecersiz_jsonld", "onem": "yuksek", "sayfa": 1, "ornekler": ["https://www.nidazeytin.com/sabun-x"]},
            {"kod": "supheli_icerik", "onem": "yuksek", "sayfa": 1, "ornekler": ["https://www.nidazeytin.com/sabun-x"]},
            {"kod": "kirik_baglanti", "onem": "yuksek", "sayfa": 1, "ornekler": ["https://www.nidazeytin.com/eski"]},
            {"kod": "h1_yok", "onem": "orta", "sayfa": 36, "ornekler": []},
            {"kod": "alt_eksik", "onem": "dusuk", "sayfa": 100, "ornekler": []}],
            "kirik_baglantilar": [{"hedef": "https://www.nidazeytin.com/eski", "durum": 404, "kaynaklar": []}]})
        b = {x["anahtar"].split(":")[0]: x for x in z.kurallari_degerlendir(ayar(), SIMDI, self.kok)}
        self.assertEqual((b["site_guvenlik"]["ajan"], b["site_guvenlik"]["onem"]), (None, "yuksek"))   # güvenlik: kullanıcıya, model yok
        self.assertEqual((b["site_kirik"]["ajan"], b["site_kirik"]["onem"]), ("web-seo", "yuksek"))
        self.assertIn("/eski (HTTP 404)", b["site_kirik"]["ayrinti"])
        self.assertEqual(b["site_seo"]["ajan"], "web-seo")
        self.assertIn("h1_yok (36)", b["site_seo"]["ayrinti"])
        self.assertNotIn("alt_eksik", b["site_seo"]["ayrinti"])                                           # düşük öncelik bulgu üretmez
        self.assertLessEqual(len(b["site_seo"]["prompt"]), ortak.MAKS_GIRDI)

    def test_dosya_yok_hatasi_gurultu_uretmez(self):
        self.ozet("pttavm", kaynak_hatalari={"siparis": "dosya yok: veri/ithal/pttavm/siparisler.csv veya .xlsx"})
        self.assertEqual(z.kurallari_degerlendir(ayar(), SIMDI, self.kok), [])
        self.ozet("pttavm", kaynak_hatalari={"siparis": "dosya yok: x", "urun": "urunler.csv: zorunlu alan eşlenemedi"})
        b = z.kurallari_degerlendir(ayar(), SIMDI, self.kok)
        self.assertEqual(len(b), 1)
        self.assertIn("urun", b[0]["baslik"])
        self.assertNotIn("siparis", b[0]["baslik"])

    def test_iptal_orani_az_pakette_tetiklenmez(self):
        self.ozet("trendyol", siparis_paketi=5, iptal_orani=0.4, iptal_paket=2)
        self.assertEqual(z.kurallari_degerlendir(ayar(), SIMDI, self.kok), [])

    def test_veri_eski_api_ve_rapor_esikleri(self):
        eski = (SIMDI - timedelta(hours=50)).isoformat()
        self.ozet("trendyol", olusturma=eski)                                   # api eşiği 36 saat -> eski
        self.ozet("pttavm", olusturma=SIMDI.isoformat(),
                  dosya_tarihleri={"siparisler": eski, "urunler": eski})         # rapor eşiği 96 saat -> eski değil
        b = z.kurallari_degerlendir(ayar(), SIMDI, self.kok)
        self.assertEqual([x["anahtar"] for x in b], ["veri_eski:trendyol"])
        self.assertIn("trendyol.py", b[0]["ayrinti"])

    def test_ayni_veri_ayni_anahtar_farkli_veri_farkli_anahtar(self):
        self.ozet("trendyol", dusuk_stok=[{"sku": "A", "baslik": "a", "stok": 1}])
        a1 = z.kurallari_degerlendir(ayar(), SIMDI, self.kok)[0]["anahtar"]
        a2 = z.kurallari_degerlendir(ayar(), SIMDI + timedelta(hours=6), self.kok)[0]["anahtar"]
        self.ozet("trendyol", dusuk_stok=[{"sku": "B", "baslik": "b", "stok": 1}])
        a3 = z.kurallari_degerlendir(ayar(), SIMDI, self.kok)[0]["anahtar"]
        self.assertEqual(a1, a2)
        self.assertNotEqual(a1, a3)

    def test_takvim_penceresi(self):
        t = [{"ad": "Yılbaşı", "tarih": "2026-12-31", "hazirlik_gun": 35, "ajan": "sosyal-medya", "prompt": "taslak"},
             {"ad": "Uzak", "tarih": "2027-05-09", "hazirlik_gun": 21, "ajan": "sosyal-medya", "prompt": "x"},
             {"ad": "Geçmiş", "tarih": "2026-11-01", "hazirlik_gun": 30, "ajan": "sosyal-medya", "prompt": "x"},
             {"ad": "Bozuk", "tarih": "yarın"}]
        b = z.kurallari_degerlendir(ayar(takvim=t), SIMDI, self.kok)
        self.assertEqual([x["anahtar"] for x in b], ["takvim:Yılbaşı:2026-12-31"])
        self.assertEqual(b[0]["ajan"], "sosyal-medya")

    def test_gunluk_ozet_kodla_ve_dikkat_listesi(self):
        self.ozet("trendyol", dusuk_stok=[{"sku": "A", "baslik": "a", "stok": 1}])
        self.ozet("temu", para_birimi_dogrulanmadi=True)
        b = z.kurallari_degerlendir(ayar(), SIMDI, self.kok)
        md = z.gunluk_ozet_uret(ayar(), SIMDI, b, self.kok)
        self.assertIn("model çağrılmadı", md)
        self.assertIn("| trendyol |", md)
        self.assertIn("TL değil/doğrulanmadı", md)
        self.assertIn("stok düşük", md)
        self.assertIn("Karar sende", md)

    def test_ayar_yukleme(self):
        with tempfile.TemporaryDirectory() as d:
            yol = os.path.join(d, "zamanlama.json")
            self.assertFalse(z.ayar_yukle(yol, os.path.join(d, "yok.json"))["etkin"])     # güvenli varsayılan
            with open(yol, "w", encoding="utf-8") as f:
                json.dump({"etkin": True, "model_gorevleri": {"gunluk_ust_sinir": 1}, "_not": "x"}, f)
            a = z.ayar_yukle(yol, os.path.join(d, "yok.json"))
            self.assertTrue(a["etkin"])
            self.assertEqual(a["model_gorevleri"]["gunluk_ust_sinir"], 1)
            self.assertFalse(a["model_gorevleri"]["etkin"])                              # derin birleştirme
            with open(yol, "w", encoding="utf-8") as f:
                f.write("{bozuk")
            self.assertFalse(z.ayar_yukle(yol, os.path.join(d, "yok.json"))["etkin"])    # bozuk dosya -> güvenli

    def test_depodaki_ornek_ayar_gecerli_ve_kapali(self):
        a = z.ayar_yukle(os.path.join(d := tempfile.mkdtemp(), "yok.json"), z.AYAR_ORNEGI)
        self.assertFalse(a["etkin"])
        self.assertFalse(a["model_gorevleri"]["etkin"])
        self.assertTrue(len(a["takvim"]) >= 3)
        for t in a["takvim"]:
            datetime.fromisoformat(t["tarih"])
            self.assertLessEqual(len(t["prompt"]), ortak.MAKS_GIRDI)
        os.rmdir(d)


class ZamanlayiciTesti(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.addCleanup(self.t.cleanup)
        self.kok = os.path.join(self.t.name, "veri")
        self.zaman = [SIMDI]
        self.olaylar, self.komutlar, self.gorevler = [], [], []
        self.gorev_hatasi = None
        self.ayarlar = ayar()
        self.zm = z.Zamanlayici(
            ayar_fn=lambda: self.ayarlar, gorev_baslat=self.gorev_baslat, olay_yaz=self.olaylar.append,
            calistir=self.calistir, simdi_fn=lambda: self.zaman[0], veri_kok=self.kok,
            durum_dosyasi=os.path.join(self.t.name, "durum.json"), gunluk_dizin=os.path.join(self.t.name, "gunluk"),
            ortam={"OZON_CLIENT_ID": "x", "OZON_API_KEY": "y"},
            oneri_dizin=os.path.join(self.t.name, "oneri"), aylik_dizin=os.path.join(self.t.name, "aylik"),
            katalog={}, hafizaya=False)
        os.makedirs(os.path.join(self.kok, "trendyol"))
        with open(os.path.join(self.kok, "trendyol", "ozet.json"), "w", encoding="utf-8") as f:
            json.dump({"olusturma": SIMDI.isoformat(), "siparis_paketi": 40, "iptal_orani": 0.0,
                       "dusuk_stok": [{"sku": "A", "baslik": "a", "stok": 1}], "kaynak_hatalari": {}}, f)

    def gorev_baslat(self, ajan, prompt=None, kaynak=None):
        if self.gorev_hatasi:
            raise self.gorev_hatasi
        self.gorevler.append((ajan, kaynak, prompt))

    def calistir(self, komut, zaman_asimi):
        self.komutlar.append(os.path.basename(komut[1]) + (" " + komut[2] if len(komut) > 2 else ""))
        return 0, ""

    def at(self, saat, gun=None):
        s = self.zaman[0]
        self.zaman[0] = s.replace(hour=int(saat[:2]), minute=int(saat[3:]), **({"day": gun} if gun else {}))

    def test_kapaliyken_hicbir_sey_yapmaz(self):
        self.ayarlar = ayar(etkin=False)
        self.assertEqual(self.zm.tik(), {"etkin": False})
        self.assertEqual((self.komutlar, self.olaylar, self.gorevler), ([], [], []))
        self.assertFalse(os.path.exists(os.path.join(self.t.name, "durum.json")))

    def test_slotlar_gunde_bir_kez_ve_ozet_saati(self):
        self.at("08:05")
        r = self.zm.tik()
        self.assertIn("cekim", r)
        self.assertNotIn("ozet", r)                      # 08:30 henüz gelmedi
        self.assertEqual(self.zm.tik(), {})              # aynı slot tekrar çalışmaz
        self.at("08:40")
        self.assertIn("ozet", self.zm.tik())
        self.assertTrue(os.path.isfile(os.path.join(self.t.name, "gunluk", "2026-12-01.md")))
        self.assertEqual(self.zm.tik(), {})
        self.at("14:10")
        self.assertIn("cekim", self.zm.tik())
        self.at("08:05", gun=2)                           # ertesi gün yeniden başlar
        self.assertIn("cekim", self.zm.tik())

    def test_gec_acilista_kacirilan_slotlar_tek_cekimde(self):
        self.at("21:00")
        self.zm.tik()
        self.assertEqual(len([o for o in self.olaylar if o.get("alt") == "oneri"]), 1)
        self.assertEqual(self.zm.tik().get("cekim"), None)   # 3 slot birden işaretlendi

    def test_model_kapaliyken_yalniz_oneri_sifir_gorev(self):
        self.at("08:05")
        self.zm.tik()
        self.assertEqual(self.gorevler, [])
        o = [x for x in self.olaylar if x.get("alt") == "oneri"]
        self.assertEqual((len(o), o[0]["ajan"]), (1, "tedarik-stok"))

    def test_model_acikken_gorev_baslar_ust_sinir_ve_bekleme(self):
        self.ayarlar = ayar(model_gorevleri={"etkin": True, "gunluk_ust_sinir": 1, "ayni_konu_bekleme_saat": 24})
        with open(os.path.join(self.kok, "trendyol", "ozet.json"), "w", encoding="utf-8") as f:
            json.dump({"olusturma": SIMDI.isoformat(), "siparis_paketi": 40, "iptal_orani": 0.0, "bekleyen_soru": 2,
                       "dusuk_stok": [{"sku": "A", "baslik": "a", "stok": 1}], "kaynak_hatalari": {}}, f)
        self.at("08:05")
        r = self.zm.tik()
        self.assertEqual(len(self.gorevler), 1)                  # üst sınır 1: ikinci bulgu bekletilir
        self.assertEqual(self.gorevler[0][1], "otomatik")
        self.assertEqual(len(r["tetik"]["bekletilen"]), 1)
        self.at("14:10")                                          # aynı gün: sınır dolu
        self.zm.tik()
        self.assertEqual(len(self.gorevler), 1)
        self.at("08:05", gun=2)                                   # ertesi gün: 24 saat dolmadı -> ilk konu tekrar tetiklenmez
        self.zaman[0] = self.zaman[0].replace(hour=8, minute=5)
        self.zm.tik()
        konular = [g[2][:30] for g in self.gorevler]
        self.assertEqual(len(set(konular)), len(konular))        # aynı konu iki kez gitmedi

    def test_ajan_mesgulse_isaretlenmez_sonra_denenir(self):
        self.ayarlar = ayar(model_gorevleri={"etkin": True, "gunluk_ust_sinir": 3, "ayni_konu_bekleme_saat": 24})
        self.gorev_hatasi = RuntimeError("ajan zaten çalışıyor")
        self.at("08:05")
        r = self.zm.tik()
        self.assertEqual(r["tetik"]["gorev"], [])
        self.assertEqual(len(r["tetik"]["bekletilen"]), 1)
        self.gorev_hatasi = None
        self.at("14:10")
        self.zm.tik()
        self.assertEqual(len(self.gorevler), 1)

    def test_cekim_komutlari_anahtara_ve_rapora_gore(self):
        k = dict(self.zm.cekim_komutlari(self.ayarlar))
        self.assertEqual(list(k), ["ozon", "nidazeytin"])         # anahtarı olan API kanalı + herkese açık site XML'i
        girdi = os.path.join(self.kok, "ithal", "pttavm")
        os.makedirs(girdi)
        with open(os.path.join(girdi, "siparisler.csv"), "w") as f:
            f.write("a;b\n")
        self.assertIn("pttavm", dict(self.zm.cekim_komutlari(self.ayarlar)))
        os.makedirs(os.path.join(self.kok, "pttavm"))
        cikti = os.path.join(self.kok, "pttavm", "ozet.json")
        with open(cikti, "w") as f:
            f.write("{}")
        os.utime(cikti, (time.time() + 60, time.time() + 60))     # çıktı rapordan yeni: yeniden içe aktarma yok
        self.assertNotIn("pttavm", dict(self.zm.cekim_komutlari(self.ayarlar)))
        self.assertNotIn("ozon", dict(self.zm.cekim_komutlari(ayar(cekim={"kapali_kanallar": ["ozon"]}))))
        self.assertNotIn("nidazeytin", dict(self.zm.cekim_komutlari(ayar(cekim={"kapali_kanallar": ["nidazeytin"]}))))

    def test_analiz_katalog_ve_kanal_verisi_varsa_son_adim_olarak_calisir(self):
        self.assertNotIn("analiz", dict(self.zm.cekim_komutlari(self.ayarlar)))        # katalog yok
        with open(os.path.join(self.kok, "urunler.csv"), "w", encoding="utf-8") as f:
            f.write("sku\nA\n")
        self.assertNotIn("analiz", dict(self.zm.cekim_komutlari(self.ayarlar)))        # kanal urunler.json yok
        with open(os.path.join(self.kok, "trendyol", "urunler.json"), "w", encoding="utf-8") as f:
            f.write("[]")
        komutlar = self.zm.cekim_komutlari(self.ayarlar)
        self.assertEqual(komutlar[-1][0], "analiz")                                    # en sonda
        self.assertNotIn("analiz", dict(self.zm.cekim_komutlari(ayar(cekim={"kapali_kanallar": ["analiz"]}))))

    def test_basarisiz_cekim_olay_yazar_ve_sunucu_dusmez(self):
        self.zm.calistir = lambda komut, t: (1, "kimlik reddedildi")
        self.at("08:05")
        self.zm.tik()
        self.assertTrue(any(o.get("alt") == "cekim_hatasi" and o["kanal"] == "ozon" for o in self.olaylar))

    def test_durum_yaniti(self):
        self.at("08:05")
        self.zm.tik()
        with open(os.path.join(self.t.name, "durum.json"), encoding="utf-8") as f:
            d = json.load(f)
        self.assertIn("son_tik", d)
        self.assertEqual(d["son_bulgular"][0]["ajan"], "tedarik-stok")


if __name__ == "__main__":
    unittest.main()
