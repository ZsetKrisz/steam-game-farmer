# Steam Game Farmer – Kézikönyv

A Steam Game Farmer a Steam gyűjtőkártya-dropjaidat farmolja azzal, hogy a
játékaidat „játszottként” jelenti a Steamnek. Soha nem indít és nem tölt le
játékokat, és csak a Steam-fiókodra van szüksége – a Steam kliensnek nem
kell futnia.

## A három felület

- **GTK felület** (`steam-game-farmer-gui`, Linux) – a teljes asztali alkalmazás.
- **Qt felület** (`steam-game-farmer-qt`, Windows és Linux) – ugyanaz a
  munkafolyamat, Windows alatt natív megjelenéssel.
- **Parancssor** (`steam-game-farmer`) – terminálokhoz és szkriptekhez.

Az alábbiak mindkét grafikus felületre vonatkoznak, kivéve, ha külön jelezzük.

## Bejelentkezés

- **Jelszó fül**: add meg a Steam felhasználónevedet és a jelszavadat. Ha a
  Steam kéri, Steam Guard kódot (e-mail vagy mobil app) kell megadnod. A
  bejelentkezés a Steam saját hitelesítési folyamatát használja, a jelszó nem
  közvetlenül a játékszervereknek megy.
- **Böngészősütik fül**: másold ki a `steamLoginSecure` és `sessionid` sütiket a
  böngésződből (Fejlesztői eszközök -> Application -> Cookies ->
  steamcommunity.com). A sütik bejelentkezési adatok – kezeld őket jelszóként.
- **Mentett munkamenet**: csak a jelszavas bejelentkezést menti a program, a
  `~/.config/steam-game-farmer/refresh_token` fájlba (Windows:
  `%APPDATA%\steam-game-farmer\`). Ha van mentett munkamenet, indításkor
  automatikusan bejelentkezik. A „Mentett bejelentkezés törlése” opcióval
  távolítható el.

Futás közben az idler „láthatatlan” (offline) állapotban jelenik meg a chatben
(a `invisible = false` beállítással kikapcsolható).

## A főoldal

![A főablak](main-window.png)

- **Lista**: minden játék, amelynél még van hátralévő kártya. A pipa
  levételével kihagyhatsz egy játékot, a szűrőmezőben kereshetsz, az alján lévő
  gomb pedig az összes látható játékot be- vagy kipipálja. A sorok gombja a
  tiltólistára teszi a játékot.
- **Kapszulák**: ugyanezek a játékok borítóképpel. Zöld keret = éppen farmolunk,
  sárga = van még kártya, de várakozik, piros = tiltólistán van (látszik, de
  soha nem farmoljuk). `single` módban kattints egy kapszulára az adott játékra
  váltáshoz; jobb klikkre menü nyílik (farmolás most, tiltólista, kitűzőoldal
  megnyitása).

![A kapszula nézet](capsules.png)

- **Játékidő-növelés**: válassz bármelyik birtokolt játékot (névkeresés vagy
  app id beírása), és farmold kitűző-ellenőrzés nélkül – korlátlanul vagy
  megadott percig. Egyszerre legfeljebb 10 játékot; a kiválasztottak kapszulaként
  megjelennek a lista felett. Farmolás közben az indító gomb a leállító gomb lesz.

![Játékidő-növelés](game-time-boost.png)

- **Tiltólista**: soha nem farmolt játékok. Jobb klikkel egy kapszulán
  eltávolíthatod. A tiltólista a `blacklist.txt`-ben tárolódik, és a
  parancssori verzió is ugyanezt használja.

Indítsd a **Farmolás indítása** gombbal. A módválasztó (`multi`, `single`,
`fast`) a címsorban van. A visszaszámláló a következő kártyaellenőrzést mutatja,
az **Ellenőrzés most** gombbal egy másodpercre rövidíthető.

Az állapotfény megmutatja, mi történik:

- kék: kész / még nem indult / befejeződött
- zöld: farmolás folyamatban
- sárga: kitűzőoldalak olvasása
- piros: lecsatlakoztunk, nem sikerült újracsatlakozni, vagy a Steam kliensedben
  játék fut

## Módok

- `multi`: az összes kiválasztott játékot egyszerre idlizni (a Steam legfeljebb
  32-őt enged).
- `single`: egyszerre egy játékot.
- `fast`: egy ideig egyszerre mindet, majd mindegyik játék kap egy rövid egyéni
  kört – ekkor osztja ki a Steam a kártyákat.

## Beállítások (fogaskerék)

- **Nyelv** – English / Magyar, vagy „Továbbiak...” a letölthető fordításokhoz.
  A GTK verzió azonnal vált, a Qt verzióhoz újraindítás kell.
- **Beállítások**
  - Bezáráskor a tálcára (a rendszertálcán tovább fut)
  - Bejelentkezés mentése (csak jelszavas belépésnél)
  - Farmolás automatikus indítása (a játékok betöltése után)
  - Alapértelmezett farmolási mód
  - Értesítések (asztali értesítés a munkamenet végén)
  - Automatikus frissítések + ellenőrzési időköz (minden indításkor / naponta /
    hetente)
  - Frissítés keresése most
  - Elérhető fordítások / fordításfájl telepítése és exportálása
  - Mentett bejelentkezés törlése, statisztika törlése, napló törlése
- **Kézikönyv**, **Statisztika**, **Névjegy**

## Frissítések

A frissítéseket aláírt manifest alapján keresi a program, és csak akkor fogadja
el őket, ha az aláírás a projekt kiadási kulcsához tartozik; a letöltött fájlt
az ellenőrző összegéhez is hasonlítja. A telepítés módját felismeri:

- AppImage: a program lecserélheti önmagát, és újraindul.
- Windows build: egy kis segédszkript cseréli le a program mappáját, és indítja újra.
- Csomagkezelővel vagy forrásból telepített verzió: csak értesítést kapsz –
  frissíts a csomagkezelőddel, `pip`-pel vagy `git pull`-lal.

## Jó tudni

- Amíg a Steam kliensedben egy játék fut, a farmolás szünetel; a játék
  bezárása után kb. 20 másodperccel folytatódik.
- Ha a „Bezáráskor a tálcára” be van kapcsolva, az ablak bezárása elrejti a
  programot; a tálcaikon menüjéből hozhatod vissza vagy léphetsz ki.
- A bepipált játékokat, a módot és az ablakméretet megjegyzi a következő indításig.
- A kártya-drop játékonként korlátozott; új kártyák jelenhetnek meg új játék
  hozzáadásakor, visszatérítéskor vagy booster csomag érkezésekor.
- Naplófájl: `~/.config/steam-game-farmer/steam-game-farmer.log`.
- Konfiguráció: `~/.config/steam-game-farmer/config.toml` (a
  `steam-game-farmer --example-config` mintát ír ki).

## Parancssori gyorssegédlet

```sh
steam-game-farmer                     # minden hátralévő kártyás játék farmolása
steam-game-farmer --mode single
steam-game-farmer --farm 440,570      # játékidő-növelés
steam-game-farmer --stats
steam-game-farmer --check-updates
steam-game-farmer --manual
```

## Hibaelhárítás

- **HTTP 429 a steamcommunity.com-ról**: a Steam korlátozza a profiloldalt; a
  program növekvő várakozással újrapróbálja, és a mentett profiladatokra esik vissza.
- **Lecsatlakozás játék közben**: a Steam nem enged két klienst egyszerre
  játszani; az idler megvárja, míg a kliensed befejezi, majd újracsatlakozik.
- **Folyton Steam Guard kódot kér**: a konfigurációs mappának írhatónak kell lennie.
- **Nincs mit farmolni**: a fiókon nincs több hátralévő kártyadrop.

## Nyilatkozat

A kártya-dropok automatizálása sértheti a Steam előfizetői szerződést – saját
felelősségre használd. Nem áll kapcsolatban a Valve-lel.

Copyright (c) 2026 Krisztian Zs. <zsetkrisz@gmail.com> – AGPL-3.0-or-later,
lásd a LICENSE fájlt.
