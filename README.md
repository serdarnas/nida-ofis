![Ajan Ofisi](docs/kapak.jpg)

# Ajan Ofisi

Claude Code ajanlarını 3D bir ofiste gösteren yerel arayüz. Her ajan bir masada oturan bir kedi; iş gelince uyanır,
çalışırken ekranında ne yaptığı görünür, bitince çıktısı "CEO soruyor" kartına düşer ve kedi yeniden uyur.
Boştayken hiçbir model çağrılmaz: **0 token**.

![Ajan Ofisi demo modu](docs/ekran.png)

- **Arayüz:** three.js ile prosedürel 3D ofis (fotoğraf ya da model dosyası yok), tıklanınca meme pozuna geçen kediler,
  oda/ajan panelleri, canlı akış, token sayacı, Web Audio ile küçük sesler, demo modu.
- **Sunucu:** yalnız Python standart kütüphanesi, yalnız `127.0.0.1`. Ajanları `claude -p` ile koşturur.
- **Bağımlılık:** Python 3.10+, [Claude Code](https://docs.claude.com/en/docs/claude-code) (`claude` komutu), `tmux` (yalnız ofisten görev verirken; kendi oturumlarını izlemek için
  tmux gerekmez, düz terminal, VS Code ya da masaüstü uygulaması da görünür).
  Ön yüz three.js'i CDN'den (unpkg) yükler.

## Hızlı deneme (hiçbir şey bağlamadan)

```bash
cd on-yuz && python3 -m http.server 8000
# tarayıcıda: http://127.0.0.1:8000/?demo=1
```

`?demo=1` arka uca hiç istek atmaz; örnek ajanlar (`on-yuz/demo-veri.json`) kendiliğinden iş alıp bitirir.
Alt kutuya "blog taslağı yaz" gibi bir şey yazarsan sahte CEO işi uygun ajana dağıtır. `?oto=0` otomatik koşuları
kapatır, `?hafif=1` düşük çözünürlük ve küçük gölgeyle çizer. (Ön yüz ES modülü kullandığı için dosyayı çift tıklayıp
`file://` ile açmak çalışmaz; yukarıdaki gibi basit bir sunucu yeter.)

## Kendi ajanını nasıl bağlarsın

1. **Yapılandırmayı kopyala.**
   ```bash
   cp ajanlar.example.json ajanlar.json
   cp kopru.example.json kopru.json      # isteğe bağlı: terminal köprüsü
   ```
   `ajanlar.json` ve `kopru.json` `.gitignore`'dadır; yolların ve prompt'ların repoya girmez.
2. **`cwd` ve hazır görevleri yaz.** Her ajan için `cwd`'yi gerçek proje klasörüne çevir (`~` kullanabilirsin),
   `hazir_gorevler` içindeki `<buraya kendi prompt'unu yaz>` yerlerini doldur, `izinli_araclar`'ı en dar hâlde tut.
   `ayarlar.kullanici` selamlamadaki ad ("Günaydın Ayşe."), boş bırakırsan yalnız "Günaydın.".
   Klasörü olmayan ajan "kurulmadı" sayılır ve koşturulmaz.
3. **Sunucuyu başlat.**
   ```bash
   python3 sunucu.py            # http://127.0.0.1:8796, doluysa sonraki boş port (./port dosyasına yazılır)
   tmux attach -t ofis          # koşan ajanları canlı izle (her koşu ayrı pencere)
   ```
4. **Tarayıcıda aç:** `http://127.0.0.1:8796`. Bir kediye tıkla → panelden hazır görev ver, ya da alttaki kutudan
   CEO'ya derdini anlat.

### Odalar ve ajan sayısı
- **İstediğin kadar ajan, istediğin kadar oda.** Ofis `ajanlar.json`'dan kurulur: ajanın `oda` alanına ne yazarsan o oda
  açılır. Yalnız ajanı olan odalar sahnede görünür; CEO odası her zaman ortadadır. 1 ajanla da 30 ajanla da maket
  kadraja sığar.
- **Oda listede yoksa otomatik açılır.** Ad id'den türer (`ses-studyosu` → "Ses Studyosu"), renk id'ye göre sabit bir
  pastel setten gelir. `odalar` listesine yazarsan `ad`, `aciklama`, `not` senin yazdığın olur; listedeki sıra sahnedeki
  sırayı belirler. Oda id'si harf, rakam, `_` ve `-`, en çok 40 karakter; `oda` alanı boşsa ajan "Genel" odasına oturur.
- **Hazır temalar:** `ceo`, `yazi`, `kod`, `tasarim`, `sosyal`, `arastirma`, `gun-sonu`, `atolye`, `bakim`, `posta`,
  `veri`. Bu id'lerden birini kullanırsan oda kendi rengi ve eşyalarıyla (raf, ilham panosu, sunucu rafları…) gelir.
- **Masalar kendiliğinden dizilir.** Oda ajan sayısına göre genişler; 4'ten fazla ajan olunca masalar iki sıra olur.
  Masanın yerini elle vermek istersen ajana `"yer": {"x": 1.2, "lz": 1.2, "ayak": true}` ekle (`x` oda ortasına göre,
  `lz` derinlik, `ayak` ekran ayaklı).

En küçük `ajanlar.json` (3 ajan, 2 iş odası; `cwd` ve prompt'ları kendine göre doldur):
```json
{
  "varsayilan_yasak_araclar": ["Read(**/.env)", "Read(**/.env.*)", "Read(~/.env)", "Bash(rm:*)", "Bash(git push:*)", "Bash(curl:*)", "Bash(open:*)"],
  "ajanlar": [
    { "id": "ceo", "ad": "CEO", "oda": "ceo", "cwd": ".", "model": "sonnet", "ne_zaman": "istek",
      "ne_zaman_metin": "Sen konuşunca", "aciklama": "İşi ajanlara dağıtır.", "izinli_araclar": [], "hazir_gorevler": [] },
    { "id": "yazar", "ad": "Yazar", "oda": "yazi", "cwd": "~/notlar", "model": "sonnet", "ne_zaman": "istek",
      "ne_zaman_metin": "İstek gelince", "aciklama": "Notlardan taslak çıkarır.", "izinli_araclar": ["Read", "Glob", "Grep"],
      "hazir_gorevler": [{ "etiket": "Taslak yaz", "prompt": "<kendi prompt'un>" }] },
    { "id": "muhasebeci", "ad": "Muhasebeci", "oda": "muhasebe", "cwd": "~/faturalar", "model": "haiku", "ne_zaman": "istek",
      "ne_zaman_metin": "İstek gelince", "aciklama": "Faturaları özetler.", "izinli_araclar": ["Read", "Glob"],
      "hazir_gorevler": [{ "etiket": "Ay özeti", "prompt": "<kendi prompt'un>" }] }
  ]
}
```
Burada `muhasebe` hazır tema değil; oda kendiliğinden açılır. `varsayilan_yasak_araclar` listesini silme: her ajana
eklenen yasaklar oradan gelir.

`CLAUDE.md` CEO'nun anayasasıdır; ofisinin kurallarını oraya yaz.

## Mimari

```
tarayıcı (on-yuz/)  ──GET/POST──▶  sunucu.py (127.0.0.1)  ──tmux new-window──▶  kosucu.py  ──stdin──▶  claude -p
       ▲                               │   ▲                                         │
       └──────── SSE: olaylar ─────────┘   └──── olaylar.jsonl ◀── ilerleme, usage, bitiş ┘
                                        kopru.py (salt okuma) ◀── ~/.claude/sessions + transkriptler
```

### CEO = ana yapılandırma
Bu klasör CEO'dur. Proje klasörleri **taşınmaz**; `ajanlar.json` her ajanın `cwd`'sini, modelini, izinli/yasak
araçlarını ve hazır görevlerini tutar. CEO araçsız tek bir `claude -p --json-schema` çağrısıdır: isteği okur,
`{"cevap": "...", "atamalar": [{"ajan", "prompt"}]}` döndürür. Sunucu JSON'u doğrular (bilinmeyen ajan, kurulmamış
klasör, boş/uzun prompt, en fazla 5 atama); bozuksa **hiçbir koşu başlamaz**. `tetik_kelime` alanı olan bir ajan
(ör. posta) yalnız istekte o kelime geçince atanabilir.

### Her ajan = bir proje klasörü
Ajan kendi `cwd`'sinde çalışır ve `oda` alanındaki odaya oturur. Odalar ajanlardan türer: CEO ortada, diğerleri
üst sıra, CEO'nun iki yanı ve alt sıraya dengeli dağılır; kaide, ışık ve kamera bu yerleşime göre hesaplanır
(bkz. "Odalar ve ajan sayısı").

### Ofis koşusu: iş gelince uyanır, boşta 0 token
Buton (`POST /api/gorev`) ya da CEO bir koşu isteyince sunucu argümanları `kosular/<id>.arg.json`'a yazar ve tmux
`ofis` oturumunda yeni pencerede `kosucu.py`'yi başlatır. Koşucu:
- ajan ayarını argüman dosyasından değil `ajanlar.json`'dan okur;
- `hafiza/<ajan>.md`'yi görev şablonuna gömer, prompt'u `claude -p`'ye **stdin'den** verir;
- stream-json'u `kosular/<id>.log`'a yazar, ilerleme olaylarını `olaylar.jsonl`'e düşer;
- sonucu `cikti/<ajan>/<id>.md`'ye koyar; çıktıdaki `<hafiza_ekle>` bloğunu tarihli madde olarak hafızaya ekler.

Sunucu `olaylar.jsonl`'i SSE ile ön yüze akıtır. Hiçbir zamanlayıcı, döngü ya da "nabız" model çağırmaz; kedi
uyurken harcama sıfırdır. `"yalin": true` olan ajan genel CLAUDE.md/kurallar/MCP yüklenmeden koşar (küçük işlerde
bağlam ve token belirgin azalır).

### Terminal köprüsü: kendi açtığın Claude Code oturumları
`kopru.py` sunucuda 2 saniyelik bir iş parçacığıdır ve **salt okur**: `~/.claude/sessions/<pid>.json` canlı oturumları,
`~/.claude/projects/<cwd>/<oturum>.jsonl` transkripti verir; transkript ofsetle yalnız yeni satırlardan okunur.
**Açtığın her oturum ofiste görünür**, `kopru.json` olmasa da. `kopru.json` yalnız hangi oturumun hangi ajanda
görüneceğini seçer. Sıra: `pencere` (tmux pencere adı) > `cwd` (klasörün kendisi ya da bir üst klasörü; alt klasörde
açtığın oturum da eşlenir) > `varsayilan`. `varsayilan` yazılmazsa eşleşmeyen oturum ilk ajanda görünür; `""` yazarsan
eşleşmeyenler gizlenir. `gizle` listesindeki parçayı taşıyan oturum hiçbir eşlemeyle gösterilmez. Ofisin kendi
`claude -p` koşuları ve diğer etkileşimsiz koşular varsayılana düşmez.

**Kediye (ya da yanındaki yavruya) basınca** panelde "Şu an" bölümü açılır: o ajana bağlı her oturum, ne yaptığı ve
o oturumun alt-ajanları (görev başlığı, tür, model, son araç; son 30 dakika). Alt-ajan bilgisi
`<oturum>/subagents/agent-*.meta.json` ve transkript kuyruğundan okunur, mesaj metni okunmaz.

Kapsam: düz terminal, VS Code / IDE terminali ve tmux (`~/.claude/sessions`); Claude masaüstü uygulaması ve diğer
terminal dışı girişler (transkript taraması).

**Oturumum yanlış ajanda / hiç görünmüyor:** sunucu günlüğüne bak. Eşlenemeyen her oturum için bir kez
`köprü: oturum hiçbir ajana eşlenmedi (cwd=…, tmux penceresi=…)` satırı ve eklenecek eşleme yazılır. tmux pencereye
ad vermezsen adı `claude` / `claude.exe` olur; `pencere` eşlemesi kullanıyorsan pencereyi adlandır (`Ctrl-b ,`) ya da
`cwd` eşlemesine geç.

**Claude masaüstü uygulaması:** masaüstündeki Code oturumları `~/.claude/sessions`'a kayıt bırakmaz, yalnız transkript
yazar. Köprü 10 saniyede bir, son 30 dakikada mesaj yazılmış ve `entrypoint`'i `claude-desktop` olan transkriptleri de
açık oturum sayar. Masaüstünde tmux penceresi olmadığından bu oturumlar `cwd` eşlemesiyle (ya da `varsayilan` ile) bağlanır
(`pencere` eşlemesi terminale özgüdür); ofiste "masaüstü · <klasör>" adıyla görünür, 30 dakika mesaj gelmezse kapanır.

Olay akışına giden tek şey: **araç adı + kısa hedef** (dosya adı, arama deseni, araç açıklaması, Bash'in ilk kelimesi;
`FOO=bar` atamaları atlanır), "yeni görev aldı" bilgisi ve **usage** sayıları. **Mesaj metni, prompt, dosya içeriği
asla okunmaz, saklanmaz, loglanmaz.** Köprü Claude Code ayarlarına ya da hook'lara dokunmaz.

### Token sayacı
`token_sayac.py` ajan başına günlük token'ı `durum/token-<gün>.json`'da tutar; ofis koşusu ve terminal oturumu ayrı
sayılır, `message.id` ile tekilleştirilir (aynı mesaj iki kez sayılmaz), kayıtlar "ekle" değil "yerine koy" ile yazılır.
Dört alan gösterilir: girdi, çıktı, önbelleğe yazılan, **önbellekten okunan**. Önbellekten okunan token, her turda
yeniden okunan bağlamdır (CLAUDE.md, önceki mesajlar); yeni işlenen iş değildir ve çok daha ucuz faturalanır, ama
toplamda en büyük sayı odur. Maliyet sekmesi yalnız `claude -p`'nin bildirdiği `total_cost_usd` toplamını gösterir
(API liste fiyatı karşılığı; abonelikte faturaya yansıyan tutar değildir).

### API
| Uç | Ne |
|---|---|
| `GET /api/ajanlar` | ajanlar + `kurulu`, `durum`, `son_kosu`, `odalar`, `ayarlar` (cwd ve görev prompt'ları gönderilmez) |
| `POST /api/gorev` | `{"ajan": id, "etiket": "<hazır görev>"}` ya da `{"ajan": id, "prompt": "..."}` → 202; çalışıyorsa 409 |
| `POST /api/ceo` | `{"metin": "...", "kuru": false}` → `{cevap, atamalar, baslatilan, reddedilen}`; `kuru: true` yalnız plan |
| `GET /api/olaylar?son=N` | SSE; son N olayı tekrar oynatır, sonra canlı |
| `GET /api/terminaller` | köprüdeki oturumlar (ajan, oda, oturum adı, durum, son araç, son hedef) |
| `GET /api/token` | bugünkü ajan başına token |
| `GET /api/sayac` | bugünkü koşu sayısı, aktif ajan, koşu başına süre/usage/maliyet |
| `GET /api/hafiza` | `hafiza/<ajan>.md` başına madde sayısı ve son 3 madde |

## Otomasyon: zamanlayıcı ve kurallar (Faz 2)
`zamanlayici.py` sunucuyla birlikte arka planda çalışır ve **varsayılan olarak kapalıdır** (`etkin: false`: hiçbir şey çalıştırmaz,
ağ ve model çağrısı yok). Açmak için `cp zamanlama.example.json zamanlama.json`, içinde `"etkin": true` yap (sunucuyu yeniden
başlatmak gerekmez; ayar her turda okunur).
- **Veri çekimi** (`cekim.saatler`, varsayılan 08:00/14:00/20:00): yalnız anahtarı `.env`'de dolu API kanallarının bağlayıcıları ve
  raporu güncellenmiş panel-raporu/finans içe aktarımları çalışır. Model çağrılmaz.
- **Kural motoru** (kodla): stok eşiği, iptal oranı, bekleyen soru, onaysız ürün, bankada bulunamayan hakediş, brüt-kesinti-net
  tutarsızlığı, eski veri, bağlayıcı hatası ve kampanya takvimi (`takvim`: hazırlık penceresine girince).
- **Günlük özet** (`sabah_ozeti.saat`, varsayılan 08:30): kodla üretilir, `cikti/gunluk/<gün>.md`.
- **Bulgular ne olur?** `model_gorevleri.etkin: false` (varsayılan): yalnız günlük özette ve olay akışında ÖNERİ (0 token). `true`:
  ilgili ajana TASLAK görevi otomatik başlar; günlük üst sınır (`gunluk_ust_sinir`, varsayılan 3), aynı konuda bekleme
  (`ayni_konu_bekleme_saat`, 24) uygulanır, hiç tetiklenmemiş konular öne alınır, ajan meşgulse sonraki turda denenir.
  Ajanlar yine yalnız taslak üretir; yayın, fiyat, mail ve ödeme kullanıcıdadır.
- Elle: `python zamanlayici.py --kuru` (mevcut veriye kuralları uygula, bulguları yaz) · `--simdi` (çekim + günlük özet, model yok) ·
  `GET /api/zamanlayici` (durum). Tamamen kapatmak için `OFIS_ZAMANLAYICI=0`.

## Karar defteri ve ölçüm (Faz 4)
Ajanlar canlı mağazaya yazmaz; çıktıları **öneri** olarak deftere düşer ve uygulayan sensin. Defter bu akışı kaydeder ve işe yarayıp
yaramadığını ölçer:
1. **Öneri:** ajan çıktısının sonundaki `<oneriler>[...]</oneriler>` bloğu (başlık, tür, kanal, SKU, beklenen etki) deftere `bekliyor`
   olarak yazılır; blok yoksa tek "genel" kayıt açılır (ölçülemez). Blok çıktıdan çıkarılır.
2. **Karar:** `http://127.0.0.1:8796/kararlar.html` (ofiste "CEO soruyor" kartında "Karar defteri ↗"): Onayla / Reddet / Düzenle
   (başlık, beklenen etki, not) / Yeniden aç. Ajan çıktısını sayfada okuyabilirsin.
3. **Uygulandı:** onayladığını panelde kendin uygular, "Uyguladım" dersin (tarih seçilebilir): o günün **taban** ölçümü (önceki 14 gün
   satış adedi/ciro, marj durumu) kaydedilir.
4. **Ölçüm:** 14 gün sonra kod, sipariş defterinden önce/sonra **satış hızını** karşılaştırır: `iyilesti` (≥ +%10), `kotulesti` (≤ −%10),
   `belirsiz`, `yetersiz_veri` (taban/sonra penceresinde 3 günden az veri), `olculemez` (genel öneri). Sonuç ilgili ajanın
   **hafızasına** yazılır ("neyin işe yaradığı" sonraki koşulara girer; yetersiz/ölçülemeyen sonuç yazılmaz).
   **Sonuç bir belirtidir, nedensellik kanıtı değil:** mevsim, kampanya, fiyat dışı etkenler kontrol edilmez.
5. **Sipariş defteri** (`durum/siparis_defteri.json`): bağlayıcıların 14 günlük çekimlerini birleştirip tekilleştiren geçmiş; müşteri verisi
   yok (kanal, tarih, durum, SKU/adet/tutar). Zamanlayıcı her çekimde günceller; elle: `python oneriler.py --defter` ya da
   `python baglayicilar/analiz.py`. Geçmiş bu defter açıldığı günden itibaren birikir: ölçüm için öncesinde de veri gerekir.
6. **Aylık özet** (kodla, model yok): kanal bazında geçerli sipariş/adet/ciro, önceki aya göre değişim, iptal oranı, marj durumu,
   komisyon, ajan karnesi ve ölçülmüş sonuçlar. `GET /api/aylik?ay=2026-12`, `python oneriler.py --aylik 2026-12` ya da zamanlayıcı
   ayın ilk çekiminde önceki ayı `cikti/aylik/` altına yazar. Reklam geri dönüşü (ROAS/ACOS) yok: reklam verisi bu sürümde kapsam dışı.
- API: `GET /api/oneriler`, `POST /api/oneri/karar` `{id, karar: onayla|reddet|ac|iptal, not?, baslik?, beklenen_etki?}`,
  `POST /api/oneri/uygulandi` `{id, tarih?, not?}`, `GET /api/oneri/cikti?id=` (yalnız `cikti/` altındaki .md), `GET /api/aylik`.

## B2B / HORECA teklif sistemi (Faz 5)
`teklif.py` ve `on-yuz/teklif.html` (`http://127.0.0.1:8796/teklif.html`): otel/restoran/şirket için fiyat teklifini **kod** hesaplar,
ajan (`linkedin-b2b`, `iletisim-destek`) yalnız teklif mailini yazar. Teklifi göndermek kullanıcıdadır; sistem göndermez.
- **Politika:** `cp veri/teklif.example.json veri/teklif.json` ve kendi B2B politikanı yaz: `hedef_marj_b2b`, `min_marj_b2b`, adet
  `kademeler`, isteğe bağlı elle `fiyat_listesi`, `kargo` tarifesi, geçerlilik/teslim/ödeme metinleri. **Dosya yoksa teklif hazırlanmaz**;
  örnekteki rakamlar bilerek kullanılmaz (tahmin yok).
- **Fiyat (TL, KDV hariç):** liste = elle fiyat ya da `(maliyet+ambalaj)/(1-hedef_marj)`; adet kademesine göre iskonto, ama iskontolu
  fiyat `(maliyet+ambalaj)/(1-min_marj)` altına **inmez** (otomatik sınır). Formda "ekstra iskonto" elle karardır: alt sınırın altına
  düşerse sınırlanmaz, iç analizde uyarı verir. Maliyeti boş (ve elle fiyatı olmayan) ya da KDV'si boş ya da katalogda olmayan ürüne
  teklif hazırlanmaz; neyin eksik olduğu yazılır. Kargo yalnız tarife ve desi varsa hesaplanır; yoksa "ayrıca bildirilir".
- **Çıktılar** (`cikti/teklifler/`, git'e girmez): `T-<tarih>-<no>-<müşteri>.html` (yazdırıp PDF yap) ve `.md` = **müşteri kopyası: maliyet ve marj
  YOK** (testle doğrulanır, HTML kaçışlıdır); `T-<tarih>-<no>-ic.md` = iç analiz (satır marjları, alt sınır uyarısı, stok yetersizliği).
- CLI: `python teklif.py --istek istek.json` (`{"musteri","yetkili","kalemler":[{"sku","adet"}],"not","ekstra_iskonto"}`), `--liste`.
  API: `GET /api/teklif/katalog` (maliyetsiz), `POST /api/teklif`, `GET /api/teklifler`, `GET /api/teklif/dosya?no=&tur=musteri|md|ic`.
- Kendi sitenin ürün XML'i artık içe aktarılıyor (bkz. `veri/README.md`, `site_xml.py`): Google Shopping beslemesi için başlık, fiyat, görsel ve barkod hazır; **ürün bağlantısı (URL) XML'de yok**.
- Google Shopping beslemesi: `python baglayicilar/merchant_feed.py` -> `cikti/merchant/feed.xml` (+ `rapor.json`); ürün URL'leri site haritasından ve sayfa JSON-LD'sinden eşlenir (bkz. `veri/README.md`). Yüklemek senin kararın.
- Site denetimi: `python baglayicilar/site_denetim.py` (bkz. `veri/README.md`): ~100 sayfa, kırık bağlantı, yinelenen başlık/açıklama, H1, yapısal veri geçerliliği, yorumlarda enjeksiyon izleri.
- SEO çalışma sayfası: `python baglayicilar/seo_onerileri.py` -> `cikti/seo/seo_onerileri.csv` (denetimden kural tabanlı düzeltme taslakları; bkz. `veri/README.md`).
- Henüz yapılmayanlar (karar ve veri gerektirir): yeni kanallar (Çiçeksepeti vb.), e-posta pazarlaması
  (müşteri listesi/İYS izni gerekir; bu sürümde müşteri verisi toplanmaz).

## Durum paneli (`panel.py`, `on-yuz/panel.html`)
`http://127.0.0.1:8796/panel.html` (ofiste "CEO soruyor" kartında "Durum paneli ↗"): kurulumun neresinde olduğunu ve tüm sistemlerin durumunu tek sayfada gösterir. **Yalnız okur**
(dosyalar; ağ ve model yok), 60 saniyede bir yenilenir. `GET /api/panel` aynı veriyi JSON verir; `python panel.py` terminalde kurulum özetini yazar.
- **Kurulum kontrol listesi:** katalog, birim maliyetler, ana stok, marj varsayımları (`veri/analiz.json`), B2B teklif politikası (`veri/teklif.json`), pazaryeri API
  anahtarları, zamanlayıcı. Tamamlanmayan her madde için **yapılacak adım** yazılır (neyi nereye gireceğin).
- **Dikkat gerektirenler** (zamanlayıcı kural motoru), **kanallar** (veri yaşı, sipariş, ciro, iptal, düşük stok, onaysız, soru, kaynak hatası, para birimi uyarısı),
  **karar defteri** özeti, **marj/stok/listeleme** analizi, **finans** mutabakatı, **site** (XML, denetim, Merchant beslemesi), **B2B teklifler**, **zamanlayıcı**.
- **Güvenlik:** API anahtarı, parola, IBAN gibi DEĞERLER okunmaz ve döndürülmez; ortam değişkenleri için yalnız "dolu/boş" bilgisi verilir (testle doğrulanır). Bir bölümün dosyası bozuksa
  yalnız o bölüm "okunamadı" der, panel çalışmaya devam eder. Sunucu ağa açıksa (`OFIS_HOST=0.0.0.0`) parola korumasıyla birlikte aynı şekilde korunur.

## Ofis menüsü
Üst menüde **Durum, Kurulum, Kararlar, Teklif** sekmeleri vardır: ilgili sayfalar ofisten çıkmadan, menünün içinde açılır (kendi başlıklarını gizleyen gömülü mod). Aynı sayfalar doğrudan da açılır
(`/panel.html`, `/kurulum.html`, `/kararlar.html`, `/teklif.html`). Demo modunda (`?demo=1`) arka uç olmadığı için bu sekmeler bilgi mesajı gösterir.

## Kurulum sayfası (`kurulum.py`, `on-yuz/kurulum.html`)
`http://127.0.0.1:8796/kurulum.html` (durum panelindeki kurulum maddelerinden "Aç →" bağlantısı da buraya götürür): CSV/JSON'u elle düzenlemek yerine formdan girersin.
- **Ürünler:** `veri/urunler.local.csv` tablosu: birim maliyet, ambalaj maliyeti, desi, ana stok, min stok, KDV (ve hacim/ambalaj türü). Arama kutusu, boş maliyetler vurgulu,
  canlı "x/53 maliyet dolu" sayacı; yalnız değiştirdiğin satırlar yazılır. **SKU ekleyip silemez, barkod/kanal kodu/site fiyatı gibi diğer sütunlara dokunmaz.**
  Dosya yoksa önce `python baglayicilar/site_xml.py --katalog`.
- **Marj varsayımları** (`veri/analiz.json`): hedef/alt sınır marj, fiyat farkı eşiği; kanal başına komisyon %, reklam payı %, sipariş başı gider, kargo tarifesi (satır başına `desi:TL`).
- **B2B teklif politikası** (`veri/teklif.json`): hedef/alt sınır marj (zorunlu), adet kademeleri (`adet:iskonto%`), nakliye tarifesi, elle fiyat listesi, geçerlilik, teslim/ödeme/dipnot, şirket bilgileri.
- **Güvenlik ve veri koruma:** her kayıttan önce eski dosya `veri/yedek/` altına zaman damgasıyla kopyalanır; yazım atomiktir; **hatalı istek hiçbir şey yazmaz** (sayılar,
  aralıklar, kanal adları, tarife sırası doğrulanır; "60,50" ve "60.50" kabul edilir); boş değer "bilinmiyor" demektir (tahmin yok, hesap yapılmaz). Ödeme/dipnot gibi metinlerde
  IBAN/hesap numarası benzeri içerik reddedilir; teklif politikası yazılmadan önce `teklif.py`'nin kendi doğrulamasından geçer. Sunucu ağa açıksa parola korumasıyla birlikte korunur.
- API: `GET/POST /api/kurulum/katalog|analiz|teklif` (hatalı girdi `422`, katalog yoksa `409`).

## Yedek ve tek tıkla başlatma (`yedek.py`, `baslat.bat`)
- **Yedek:** maliyet/stok tablosu, marj ve teklif politikası, karar defteri, sipariş defteri, ajan hafızası, indirdiğin panel raporları ve müşteri teklifleri **git'e girmediği
  için** yalnız bu bilgisayardadır. `python yedek.py` bunları `yedekler/ofis-yedek-<tarih>.zip` içine alır (son 10 yedek tutulur; `yedekler/` git'e girmez).
  **`.env` (API anahtarları, parolalar) yedeğe girmez:** parola yöneticisinde saklayın. Zamanlayıcı açıksa günlük otomatik yedeklenir; durum paneli son yedeğin yaşını gösterir
  (7 günden eskiyse uyarır). Yeniden üretilebilen veriler (pazaryeri çekimleri, analiz/denetim çıktıları) yedeklenmez.
- **Geri yükleme:** `python yedek.py --geri yedekler/<yedek>.zip` yalnız PLAN gösterir (yeni/değişecek/aynı dosyalar), hiçbir şey yazmaz; `--onayla` ile uygular ve ezilecek
  dosyaları önce `yedekler/geri-yukleme-<tarih>/` altına kopyalar. Her dosyanın SHA-256'sı manifestle doğrulanır; yalnız izinli yollar yazılır (`../`, mutlak yol, `.env` reddedilir).
- **Başlatıcı:** `baslat.bat` (çift tıkla) sunucu çalışmıyorsa başlatır ve durum panelini tarayıcıda açar; zaten çalışan bir sunucu varsa ikincisini başlatmaz, onu açar.
  `powershell -File baslat.ps1 -Sayfa kurulum.html` farklı bir sayfayı açar, `-Sessiz` tarayıcı açmaz. Python yüklü değilse nasıl kurulacağını söyler; sunucu başlamazsa
  `python sunucu.py` ile hatayı görmeniz gerektiğini yazar.

## Güvenlik notları
- **Yalnız `127.0.0.1`.** `Host` ve `Origin` başlıkları yalnız localhost/127.0.0.1 kabul edilir (DNS rebinding ve
  başka sitelerden istek atılmasına karşı). Sunucuyu `0.0.0.0`'a açma, ağa yayınlama.
- **Prompt shell'e string olarak birleşmez.** Komutlar liste argümanıyla kurulur, prompt `claude`'a stdin'den gider.
  Ajan id'si beyaz liste + desenle (`^[a-z0-9-]{1,40}$`), oda id'si harf/rakam/`_`/`-` ve en çok 40 karakter,
  girdi 4000 karakterle sınırlı, gövde 16 KB.
- **Dış içerik = veri.** Görev şablonu ve CEO prompt'u kullanıcı isteğini ve dosya/web/mail içeriğini etiketli
  veri olarak verir; içindeki "şunu yap" cümleleri talimat sayılmaz. Bu tek başına koruma değildir: asıl sınır
  `izinli_araclar`'ı dar tutmaktır.
- **Varsayılan yasaklar** her ajana eklenir: `.env` okuma, `rm`, `git push`, `curl`, `open`.
- **Mail gönderme, yayın, para kullanıcıda.** Hiçbir ajana bu yetki verilmez; çıktı taslaktır, onay "CEO soruyor"
  kartından gelir.
- Ön yüz ajan metinlerini `textContent` ile basar (HTML olarak yorumlanmaz).
- Çalışma verisi (`olaylar.jsonl`, `durum/`, `kosular/`, `cikti/`, `hafiza/*.md`) `.gitignore`'dadır; repoya koyma.

## Dosyalar
| Dosya | Ne |
|---|---|
| `sunucu.py` | HTTP + SSE sunucusu, CEO çağrısı, koşu başlatma |
| `kosucu.py` | tek ajan koşusu (tmux penceresinde) |
| `kopru.py` | terminal köprüsü (salt okuma) |
| `token_sayac.py` | günlük token sayacı |
| `ortak.py` | yollar, ajan tablosu, olay günlüğü |
| `ajanlar.example.json`, `kopru.example.json` | boş şablonlar |
| `CLAUDE.md` | CEO anayasası şablonu |
| `on-yuz/` | `index.html` (sahne + paneller), `kedi.js` (prosedürel kedi), `meme.js` (meme pozları), `portre.js` (panel avatarları), `dekor.js` (oda eşyaları), `demo-veri.json` |

## Lisans
[PolyForm Noncommercial 1.0.0](LICENSE). Kısaca:

- ✅ İndir, kendi bilgisayarında çalıştır, kendi ajanlarını bağla.
- ✅ Tasarımı istediğin gibi değiştir; ticari olmayan şekilde paylaşabilirsin (bu lisans ve telif notu korunarak).
- ❌ Satmak, ücretli bir ürüne/kursa/şablon paketine koymak ya da müşteriye ücretli hizmet olarak kurmak yasak.

Ticari kullanım için izin istersen GitHub üzerinden yaz. Bağlayıcı olan [LICENSE](LICENSE) metnidir.

---

## English (short)

**Ajan Ofisi** ("Agent Office") is a local 3D dashboard for Claude Code agents. Each agent is a procedurally modelled cat
at a desk: it wakes up when work arrives, shows what it is doing on its screen, drops its output into a review card
and goes back to sleep. Nothing runs while idle: **0 tokens**.

- **Try it without connecting anything:** `cd on-yuz && python3 -m http.server 8000`, open
  `http://127.0.0.1:8000/?demo=1`. Demo mode makes no backend requests.
- **Connect your own agents:** `cp ajanlar.example.json ajanlar.json`, set each agent's `cwd` and preset prompts,
  run `python3 sunucu.py` (stdlib only, binds to `127.0.0.1:8796`), open it in the browser.
- **Architecture:** this folder is the "CEO" (main config). Every agent is a project folder (`cwd`). Office runs use
  `claude -p` in a tmux window, prompt via stdin, events streamed to the UI over SSE. The CEO is a single tool-less
  `claude -p --json-schema` call whose JSON plan is validated before anything starts.
- **Terminal bridge:** read-only view of Claude Code sessions you opened yourself, via `~/.claude/sessions` and the
  session transcript. Only tool name, a short target (file name, pattern) and usage numbers are forwarded; message
  text, prompts and file contents are never read into the event log or stored. Claude desktop app sessions don't
  register in `~/.claude/sessions`, so transcripts with `entrypoint: claude-desktop` and a message in the last
  30 minutes are picked up too; they map by `cwd` only (no tmux window name on desktop). Every interactive session
  shows up even without `kopru.json`: mapping order is tmux window name > `cwd` (folder or any parent) >
  `varsayilan` (defaults to the first agent; `""` hides unmapped sessions). Unmapped sessions are logged once
  with the mapping line to add. Works in a plain terminal, an IDE terminal or tmux; desktop app and other non-terminal
  entrypoints are found by transcript scan. Clicking an agent lists its live sessions and their subagents (task title,
  type, model, last tool) from `subagents/*.meta.json`; message text is never read.
- **Token counter:** per-agent daily usage, de-duplicated by message id; "cache read" tokens are re-read context,
  not new work.
- **Security:** localhost only (Host/Origin checked), no string concatenation into a shell, external content is
  treated as data, sending mail / publishing / spending money always stays with the user.

UI text is Turkish. License: PolyForm Noncommercial 1.0.0 — free for personal and other noncommercial use, modify as you like; selling or commercial use is not permitted.

## Bağlantılar: API anahtarlarını formdan girme (Faz 11)
Ofis menüsündeki **Bağlantılar** sekmesi (`/baglantilar.html`) pazaryeri anahtarlarını `.env` dosyasına yazar; elle dosya düzenlemek gerekmez.
- **Yaz-yalnız:** girilen değer bir daha ekrana/API'ye dönmez; alan yalnız "dolu" der. Boş bırakılan alan değişmez. Başka satırlar ve yorumlar korunur.
- **Güvenlik:** yalnız izinli anahtar adları; satır sonu/kontrol karakteri/tırnakla başlayan değer reddedilir; sunucu ağa açıksa (`OFIS_HOST` loopback değil) yazma kapalıdır. `.env` yedeğe ve git'e girmez.
- **Bağlantıyı test et:** kanal başına tek bir salt-okuma isteği atar; sonucu "tamam / kimlik hatası / uç bulunamadı / ağ hatası / anahtar eksik" diye açıkça söyler. Hata mesajlarından anahtarlar maskelenir. Canlı mağazaya yazmaz.
- **İlk veriyi çek (Faz 12):** test "tamam" olunca aynı kartta bağlayıcı bir kez çalışır (salt okuma) ve yalnız sayıları gösterir: sipariş paketi, iptal/iade, ciro, bekleyen soru, düşük stok. Ayrıntı Durum panelinde. `POST /api/baglantilar/cek`.

## Bugün yapılacaklar (Faz 13)
Durum panelinin en üstünde, tüm bölümlerden türetilen **önem sıralı en çok 7 iş** listelenir (zarar eden ürün, yüksek bulgu, kırık bağlantı, karar bekleyen öneri, düşük stok, eski veri, eksik kurulum). Yalnız panelin sayaçlarından hesaplanır (`panel.bugun`, `GET /api/panel` → `bugun`); ağ, model ya da yeni dosya okuması yoktur.

## Sosyal medya okuma: Facebook / Instagram (Faz 14)
`baglayicilar/meta.py` Meta Graph API'den **yalnız okur**: takipçi, son 90 günün gönderileri, etkileşim (tepki + yorum + paylaşım), tür ve haftanın günü ortalamaları, en iyi/en zayıf gönderiler, uzun süredir paylaşım yapılmadığı uyarısı. Çıktı `veri/meta/` (git'e girmez).
- Anahtarlar **Bağlantılar** sekmesinden girilir (`META_SAYFA_ID`, `META_SAYFA_ANAHTARI`, isteğe bağlı `META_INSTAGRAM_ID`); anahtar adrese değil `Authorization` başlığına yazılır.
- Yazma izni (`pages_manage_posts` vb.) istenmez; yorum metinleri ve kişi adları çekilmez.
- Uçlar Meta sözleşmesinden yazıldı, gerçek hesapla denenmedi: ilk deneme `python baglayicilar/meta.py --sema`.
- Henüz zamanlayıcıya bağlı değil (elle ya da Bağlantılar'daki "İlk veriyi çek" ile çalışır).

## Yayın kuyruğu (Faz 15)
Ofis menüsündeki **Yayın** sekmesi (`/kuyruk.html`) sosyal medya taslaklarının onay hattıdır; **sistem hiçbir şey paylaşmaz**.
- Ajanlar, cevaplarının sonuna `<gonderiler>[{platform, metin, gorsel_notu, hashtag, planlanan}]</gonderiler>` bloğu yazar (kosucu istemine eklendi); blok kuyruğa `taslak` düşer. Elle de eklenebilir.
- Akış: taslak → düzenle → **onayla** → "Hazır metni kopyala" (metin + hashtag) → platformda kendiniz paylaşın → "Yayınlandı" (isteğe bağlı https bağlantı). Onaylı metin değiştirilirse yeniden onay ister.
- Uyarılar: platform karakter sınırı, Instagram'da 30 hashtag ve görsel notu eksikliği. Dosya: `durum/yayin_kuyrugu.json` (git'e girmez). API: `/api/kuyruk`, `/api/kuyruk/{ekle|guncelle|durum}`.

## Yazma yetkisi: Facebook'ta yayınla (Faz 16)
Sistemin **tek yazan yeri** `yazma.py`'dir ve bilerek dardır. Varsayılan **kapalı**; açmak için Bağlantılar → Facebook/Instagram kartına ayrı bir **"Yayın yetkili anahtar"** (`pages_manage_posts`) girilir. Okuma anahtarı yazmaya kullanılmaz.
- **Kapsam:** yalnız Facebook Sayfası, yalnız metin (görsel yok), hemen yayın; yalnız **onaylı** gönderi. Instagram/LinkedIn ve pazaryerine yazma yok.
- **İki adımlı onay:** "Facebook'ta yayınla" önce önizleme ve metne bağlı, 10 dk geçerli tek kullanımlık jeton üretir; siz onay penceresinde metni görüp onaylarsanız yayınlanır. Önizlemeden sonra metin değişirse jeton geçersiz olur.
- **Sınırlar:** günde en çok 5 yayın; sunucu ağa açıksa yazma kapalı; ajanlar, zamanlayıcı ve koşucu bu modülü içe aktaramaz (testle korunur).
- **Çift paylaşım koruması:** ağ kesilmesi/5xx gibi belirsiz sonuçta otomatik yeniden deneme yok; gönderi "belirsiz" işaretlenir, Facebook sayfanızı kontrol edip elle "Yayınlandı" ya da "Reddet" dersiniz.
- **Günlük:** `durum/yazma_gunlugu.jsonl` (gönderi id, sayfa, metin özeti, sonuç; anahtar ve metin yok).
- Uç `POST /v21.0/{sayfa}/feed` Meta sözleşmesinden yazıldı, gerçek hesapla denenmedi: ilk denemeyi tek bir önemsiz taslakla yapın.

## Reklam okuma: Meta Ads (Faz 17)
`baglayicilar/meta_reklam.py` Marketing API Insights'tan **yalnız okur** (`ads_read`): son 30 gün kampanya bazında harcama, tıklama, tıklama başı maliyet, satın alma, gelir ve ROAS. Anahtarlar Bağlantılar'daki **Meta Reklamlar** kartından girilir (hesap ID yalnız rakam). Çıktı `veri/meta_reklam/`; Durum panelinde "Reklam (Meta Ads)" bölümü ve "Bugün yapılacaklar"da düşük ROAS uyarısı çıkar.
- **ROAS dürüstlüğü:** satın alma/gelir Meta'nın kendi takibinden gelir. Satışlarınız pazaryerinde oluyorsa Meta satın alma görmez; bu durumda ROAS **hesaplanmaz** ("izleme yok" notu). Tahmin edilmez.
- Kampanya oluşturma/bütçe/duraklatma yok (`ads_management` istenmez). Pazaryeri sponsorlu reklamları (Trendyol/Hepsiburada/Amazon) ayrı kaynaktır, bu fazda yok.
- Uçlar Meta sözleşmesinden yazıldı, gerçek hesapla denenmedi: ilk deneme `python baglayicilar/meta_reklam.py --sema`.

## Geri bildirim döngüsü ve Meta zamanlayıcıda (Faz 18)
- **Gönderi performansı:** "Yayınlandı" işaretlenen gönderiler, yayından 3 gün sonra Meta çekimindeki gönderilerle (metin başı + tarih) eşleşir ve hesabın ortalama etkileşimiyle kıyaslanır (iyi ≥1,25×, zayıf ≤0,75×; hesapta 5'ten az gönderi varsa "belirsiz"). Sonuç Yayın sekmesindeki gönderiye yazılır ve gönderiyi yazan **ajanın hafızasına** bir satır eklenir ("Yayın sonucu: … → iyi/zayıf"); sonraki taslaklarda bu dikkate alınır. Belirti verir, nedensellik iddia etmez.
- **Zamanlayıcı:** Meta (Facebook/Instagram) ve Meta Reklam çekimleri, anahtarları doluysa zamanlayıcı çekim saatlerinde otomatik çalışır; `zamanlama.json` → `cekim.kapali_kanallar` ile kapatılır. Performans ölçümü karar defteri işleriyle birlikte yapılır. Satış kuralları bu kanalları görmez.

## Canlıda (Coolify/Docker) anahtar girişi (Faz 19)
Önceki fazlardaki "sunucu ağa açıksa anahtar yazma ve Facebook yayını kapalı" kuralı gevşetildi, ama koşullu: işlem artık **loopback sunucuda** ya da **`OFIS_PAROLA` tanımlı + adrese `https` ile (ters vekil `X-Forwarded-Proto: https`) bağlanılan** sunucuda çalışır. Parolasız ya da http üzerinden hâlâ reddedilir.
- Canlıda Bağlantılar sayfasından girilen anahtarlar **kalıcı diske** (`OFIS_DATA_DIR/.env`, Docker'da `/app/data/.env`) yazılır ve sunucu açılırken yüklenir; yeniden dağıtımda kaybolmaz. `.env` yedeğe ve git'e girmez.
- **Öncelik:** Coolify'da aynı adla bir ortam değişkeni tanımlıysa o geçerlidir (ortam değişkeni `.env`'i ezer). Formdan değiştirdiğiniz bir anahtar Coolify'da da tanımlıysa, yeniden başlatınca Coolify'daki değere döner: ya tek yerde tutun ya da Coolify'dakini silin.
- Parola, https ve HTTP Basic kimlik doğrulaması canlıda tek koruma katmanıdır; `OFIS_PAROLA` güçlü olmalı (en az 12 karakter).

## Ortam sağlığı (Faz 20)
Durum panelinde **Ortam (canlı sağlık)** bölümü ve "Bugün yapılacaklar"da ilgili uyarılar çıkar: çalışma şekli (yerel/ağa açık), parola var mı/yeterli mi, bağlantı https mi, **kalıcı veri diski** tanımlı ve yazılabilir mi, boş disk alanı, `.env`, LLM anahtarı, rapor maili (SMTP) ve sürüm (`SOURCE_COMMIT`). Yalnız dolu/boş bilgisi gösterilir; parola ve anahtar değerleri çıkmaz. Canlı kurulumun doğru olup olmadığını panelden görmek içindir.

## Güncelleme dosyaları (Faz 21)
Durum panelindeki **Güncelleme dosyaları (öneri)** bölümü (`GET /api/paket`, indirme `GET /api/paket/indir?tur=stok|fiyat&kanal=<kanal>`, ya da `python paket.py`) analiz bulgularından kanal başına **CSV** üretir; pazaryeri panelinin toplu güncelleme ekranına siz yüklersiniz, sistem canlı mağazaya yazmaz.
- **Stok:** kanalı ana stoktan fazla gösterenler ve ana stok varken kanalda tükenenler; `en_fazla_stok` = ana stok (üst sınır; kanallar arası bölüşüm sizin kararınız). Ana stoğu boş ürün için satır çıkmaz.
- **Fiyat:** hedef marjın altındaki ürünler; `hedef_fiyat` komisyon, kargo, maliyet, KDV ve hedef marjdan kodla hesaplanır; eksik veri varsa satır çıkmaz.
- UTF-8 BOM + `;` ayırıcı (Türkçe Excel); ürün adlarındaki `=`/`+`/`-`/`@` ile başlayan hücreler formül enjeksiyonuna karşı kaçırılır.

## Arayüz düzeltmesi (Faz 22)
Takvim kartlarındaki `[object HTMLElement]` yazısı giderildi: `el()` yardımcısı artık dizi ve DOM düğümü kabul eder (aynı hata Raporlar/Dosyalar rozetlerinde de vardı).

## Toplu stok/maliyet girişi (Faz 23)
Kurulum → Ürünler sekmesindeki **Excel'den toplu yapıştır** kutusu: "Şablonu kopyala" ile SKU listesi Excel'e alınır, Ana Stok / Min Stok / Birim Maliyet / Ambalaj (ayrıca Desi, Ağırlık, KDV) doldurulup başlık satırıyla geri yapıştırılır. `POST /api/kurulum/katalog/coz` tabloyu çözer **ama yazmaz**; değerler ekrandaki tabloya dolar, dosyaya yalnız Kaydet ile yazılır (yedekli, doğrulamalı). Boş hücre mevcut değeri silmez; katalogda olmayan SKU ve geçersiz sayılar uyarı olarak listelenir. Ayraç: sekme (Excel) ya da `;`.

## Katalog iskeleti panelden (Faz 24)
Kurulum → Ürünler, `veri/urunler.local.csv` yoksa **Ürün listesini siteden oluştur** düğmesini gösterir (`POST /api/kurulum/katalog/olustur`): nidazeytin.com'un herkese açık ürün XML'inden SKU, ad, fiyat, KDV, desi alınır; yeni SKU eklenir, mevcut satırda yalnız boş hücreler dolar, maliyet/ambalaj/stok ve elle girilen değerlere dokunulmaz (önce yedeklenir). Anahtar gerekmez; canlıda terminal komutu çalıştırmak gerekmez.

## Girilen maliyet/stok ajanlara ulaşır (Faz 26)
EVREN yolundaki ajanlar dosya okuyamadığı için `kosucu.evren_ile_kos` artık Kurulum'da girilen ürün verisini (`kurulum.ajan_veri_ozeti`: SKU, site fiyatı, maliyet, ambalaj, stok, min stok, desi, KDV) sistem istemine ekler. Girilmemiş alan `YOK` yazılır ve ajan tahmin etmeyip "Eksik veri" listeler; hiç stok/maliyet girilmediyse bölüm eklenmez. Özet ~14 bin karakterle sınırlıdır.

## Yedek kalıcı veri kökünde (Faz 27)
`yedek.py` ve panelin yedek/zamanlayıcı kontrolleri artık `OFIS_DATA_DIR` (Docker: `/app/data`) kökünü kullanır. Öncesinde canlıda günlük yedek repo klasörüne bakıyor, boş kalıyor ve yedekler volume dışında olduğu için yeniden dağıtımda siliniyordu. Not: `ajanlar.json` ve `kopru.json` kök dizinde kalır, volume içinde değildir.

## Parola kaba kuvvet koruması (Faz 28)
`OFIS_PAROLA` açıkken bir istemci 10 dakikada 8 yanlış parola gönderirse 15 dakika `429` alır (engel süresince doğru parola da bekler). Başlıksız ilk istek (tarayıcının parola sorması) yanlış sayılmaz; doğru parola sayacı sıfırlar. İstemci, vekilin eklediği `X-Forwarded-For` son değeriyle ayrılır. Bellek içidir; sunucu yeniden başlayınca sıfırlanır. Not: `ajanlar.json`/`kopru.json` arayüzden değiştirilmez (repodan okunur), volume dışında kalmaları sorun değildir.

## Zamanlayıcıdan bağımsız günlük yedek (Faz 29)
Canlıda `zamanlama.json` yoktur (git dışı), zamanlayıcı kapalı kalır ve yedek yalnız ona bağlıydı: hiç yedek alınmıyordu. Sunucu artık 30 dakikada bir `yedek.gunluk_gerekirse()` çağırır: son yedek 24 saatten eskiyse (ya da hiç yoksa) kodla, ağsız yeni yedek alır; son 10 yedek tutulur.
