# Steam Game Farmer – Kézikönyv

A Steam Game Farmer a Steam játékkártya-dropjaidat farmolja azzal, hogy a
játékaidat „játszottként” jelenti a Steamnek. Nem indít és nem tölt le
játékokat.

## Bejelentkezés

- **Jelszó fül**: add meg a Steam felhasználónevedet és a jelszavadat. Ha a
  Steam kéri, meg kell adnod egy Steam Guard kódot (e-mail vagy mobil app).
  Az első sikeres bejelentkezés után a munkamenet-token elmentődik, így a
  későbbi indításokhoz általában nem kell jelszó. A token helye:
  `~/.config/steam-game-farmer/refresh_token`.
- **Böngészősütik fül**: másold ki a `steamLoginSecure` és `sessionid` sütiket a
  böngésződből (Fejlesztői eszközök -> Application -> Cookies ->
  steamcommunity.com). A sütik bejelentkezési adatok, kezeld őket jelszóként.

Futás közben az idler „láthatatlan” (offline) állapotban jelenik meg a chatben
(a `invisible = false` beállítással kikapcsolható).

## A főoldal

- **Lista**: minden játék, amelynél még van hátralévő kártya. A pipa
  levételével kihagyhatsz egy játékot, a szűrőmezőben kereshetsz, az alján lévő
  gomb pedig az összes látható játékot be- vagy kipipálja.
- **Kapszulák**: ugyanezek a játékok borítóképpel. Zöld keret = éppen farmolunk,
  sárga = van még kártya, de várakozik, piros = tiltólistán van (látszik, de
  soha nem farmoljuk). `single` módban kattints egy kapszulára az adott játékra
  váltáshoz; jobb klikkre menü nyílik (farmolás most, hozzáadás a
  tiltólistához, kitűzőoldal megnyitása).
- **Játékidő-növelés**: válassz bármelyik birtokolt játékot (névkeresés vagy
  app id beírása), és farmold korlátlanul vagy megadott percig. Egyszerre
  legfeljebb 10 játék; a kiválasztottak kapszulaként megjelennek a lista felett.
- **Tiltólista**: soha nem farmolt játékok. Vidd az egeret egy kapszula fölé, és
  kattints az X-re az eltávolításhoz. A lista nézetben minden sor gombja
  hozzáadja a játékot a tiltólistához.

Idling indítása: **Start farming**; a módválasztó (`multi`, `single`, `fast`) a
címsorban van. A visszaszámláló a következő kártyaellenőrzést mutatja az
**Ellenőrzés most** gombbal egy másodpercre lerövidíthető.

## Módok

- `multi`: az összes kiválasztott játékot egyszerre idlizni (a Steam legfeljebb
  32-őt enged).
- `single`: egyszerre egy játékot.
- `fast`: egy ideig egyszerre mindet, majd mindegyik játék kap egy rövid egyéni
  kört – ekkor osztja ki a Steam a kártyákat.

## Beállítások (fogaskerék)

- Nyelv (English / Magyar)
- Beállítások: bezáráskor tálcára, bejelentkezés mentése, automatikus
  farmolásindítás, alapértelmezett farmolási mód, mentett bejelentkezés
  törlése, napló törlése
- Kézikönyv (ez a szöveg), statisztika a korábbi munkamenetekről, Névjegy

## Frissítések

A Beállításokban bekapcsolt **Automatikus frissítések** esetén a program új verziót kereshet
(minden indításkor, naponta vagy hetente) a `config.toml`-ban megadott
`update_url` címen. Csak a projekt kiadási kulcsával aláírt frissítéseket
fogadja el, és a letöltött fájlt az aláírt manifestben szereplő ellenőrző
összeghez hasonlítja. Semmit nem telepít automatikusan – a letöltött fájl a
`~/.config/steam-game-farmer/updates/` könyvtárba kerül.

## Jó tudni

- Amíg a Steam kliensedben egy játék fut, a farmolás szünetel. A játék
  bezárása után kb. 20 másodperccel folytatódik.
- Ha farmolás közben bezárod az ablakot, a program tovább fut a
  rendszertálcán (bal klikk a tálcaikonon: ablak előhozása, jobb klikk:
  Show window / Quit). A munkamenet végéről asztali értesítés számol be.
- A főablak megjegyzi a bepipált játékokat, a módot és az ablakméretet a
  következő indításig. A befejezett munkamenetek statisztikái a
  beállítások menüben találhatók.
- A kártya-drop játékonként korlátozott; új kártyák jelenhetnek meg új játék
  hozzáadásakor, visszatérítéskor vagy booster csomag érkezésekor.
- Naplófájl: `~/.config/steam-game-farmer/steam-game-farmer.log`.
- Konfiguráció: `~/.config/steam-game-farmer/config.toml` (lásd
  `--example-config`).
- A kártya-dropok automatizálása sértheti a Steam előfizetői szerződést –
  saját felelősségre használd.
