# Changelog

Alle merkbare wijzigingen aan Kiosk Player staan in dit bestand. Het nieuwste staat bovenaan.

De indeling volgt [Keep a Changelog](https://keepachangelog.com/nl/1.1.0/). De versienummers volgen [semantic versioning](https://semver.org/lang/nl/):

- **Major** (3.0.0): je moet zelf iets doen, zoals de installatie opnieuw uitvoeren. Dat staat er dan bij.
- **Minor** (2.1.0): er is iets bijgekomen. Bijwerken via de website is genoeg.
- **Patch** (2.0.1): alleen oplossingen.

Elke versie staat ook als release op [GitHub](https://github.com/luukderooij/Kiosk-player/releases). Welke versie er draait, zie je in **Instellingen → Over deze kiosk**.

## [2.1.0] - 2026-11-30

### Toegevoegd

- **Webpagina's in een wachtrij.** Met **Webpagina toevoegen** zet je een website tussen je video's en afbeeldingen, met het aantal seconden dat hij in beeld blijft. De pagina draait live in een browser op de kiosk: Microsoft Edge op Windows, Chromium op Ubuntu. Animaties en dashboards die zichzelf verversen werken dus gewoon. Pagina's met inloggen kunnen ook: log één keer in op de kiosk zelf, en de browser onthoudt het. Op de pagina **Nu** zie je welke webpagina er staat, en met **Vorige** en **Volgende** blader je erdoorheen.
- Webpagina's staan **op het volledige scherm**, zonder adresbalk.
- **Cookiemeldingen worden automatisch geaccepteerd.** Kiosk Player klikt op "Alles accepteren" of een vergelijkbare knop, zodat de melding niet voor de pagina blijft staan. Zit de melding in een venster van een ander domein, dan lukt dat niet altijd. Klik hem dan één keer met de hand weg op de kiosk; de browser onthoudt de keuze. Dit staat standaard aan en is uit te zetten onder **Instellingen**.
- Onder **Instellingen → Over deze kiosk** staat welke browser Kiosk Player gebruikt.
- **Ontbrekende onderdelen installeert Kiosk Player op Ubuntu zelf**, ook na een update via de website. Ontbreekt VLC, ffmpeg of Chromium, dan installeert hij het op de achtergrond. In het logboek op de pagina **Nu** zie je hoe dat gaat. Dat kan alleen voor een vaste lijst onderdelen; het installatiescript zet die lijst in een bestand van root. Bij het verwijderen verdwijnt hij weer.

Op Windows hoef je niets te doen. Op Ubuntu is Chromium nodig voor webpagina's, en daarvoor moet je de installatie één keer opnieuw uitvoeren. Die installeert Chromium meteen, en vanaf dan doet Kiosk Player het zelf. Wil je niet opnieuw installeren, dan kan het ook met `sudo snap install chromium`. Zonder browser worden webpagina's overgeslagen en speelt de rest van de wachtrij gewoon.

Ga je terug naar een oudere versie, dan slaat die de webpagina's in een wachtrij over.

## [2.0.0] - 2026-11-26

Voer na het bijwerken de installatie één keer opnieuw uit, met de nieuwe regel uit de README. Dan krijg je het verwijderscript en werkt bijwerken via de website. Media, wachtrijen, planning en wachtwoord blijven bewaard.

### Toegevoegd

- **Verwijderen zonder de installatiemap.** Het installatiescript zet nu een verwijderscript op de kiosk. Op Ubuntu verwijder je met `sudo kiosk-player-uninstall`. Op Windows staat Kiosk Player in **Instellingen → Apps**, en daar verwijder je het zoals elk ander programma. Bij een installatie in één regel bleef er voorheen geen verwijderscript achter. Voer de installatie één keer opnieuw uit om het te krijgen. (`762bdfc`)
- **Changelog in de webinterface.** Met **Wat is er nieuw** in het paneel Software-update lees je de changelog van de gekozen branch voordat je bijwerkt. Bij **Over deze kiosk** staat de changelog van de versie die nu draait. (`46a0826`)
- **Installeren in één regel.** Op Ubuntu met `curl … | bash`, op Windows met `irm … | iex` in PowerShell of via cmd. Met `KIOSK_BRANCH` en `KIOSK_PORT` kies je een andere branch of poort. Na zo'n installatie weet het paneel Software-update meteen welke versie er draait. Zie *Snel installeren* in de README. (`369d1b7`)
- **Windows 10 en 11** worden ondersteund, naast Ubuntu 24.04. `install.ps1` installeert zonder administratorrechten, haalt Python, VLC en ffmpeg op met winget, en start Kiosk Player bij het inloggen via de geplande taak *Kiosk Player*. `uninstall.ps1` verwijdert het weer. Op de pagina Instellingen staan het systeem en de gevonden vlc.exe; het veld Display staat daar alleen nog op Ubuntu. (`a21c426`)
- **Bijwerken via de website**, in het paneel **Instellingen → Software-update**. Je ziet welke versie er draait en wat er nieuw is op GitHub. Je kunt bijwerken, een andere branch als testversie installeren, en de vorige versie terugzetten. Start een nieuwe versie drie keer niet goed op, dan zet Kiosk Player vanzelf de vorige versie terug. (`8fb2345`)
- Automatische tests op GitHub bij elke wijziging, op Ubuntu en op Windows. (`73ca6b6`, `a21c426`)

### Gewijzigd

- **De installatiescripts staan nu in de map `scripts/`.** De regels om in één keer te installeren zijn daardoor veranderd: het adres eindigt nu op `/main/scripts/get.sh` of `/main/scripts/get.ps1`. De oude adressen werken niet meer. Installeer je vanuit een download, gebruik dan `sudo ./scripts/install.sh` of `.\scripts\install.ps1`.
- **Versienummers** volgen nu semantic versioning, en elke versie verschijnt als release op GitHub. Na versie 1.0 is dit versie 2.0.0.
- De pagina **Nu** en de rest van de webinterface blijven reageren terwijl VLC start of stopt. Voorheen kon de interface daarbij een paar seconden vastlopen. (`73ca6b6`)
- `install.sh` maakt de kioskgebruiker eigenaar van `/opt/kiosk-player`, zodat bijwerken via de website kan. Op een bestaande installatie moet je daarvoor eenmalig de installatie opnieuw uitvoeren. (`8fb2345`)

### Opgelost

- Versie `a21c426` en `369d1b7` startten niet als waitress geïnstalleerd was, en dat is bij elke installatie zo, op Ubuntu en op Windows. Heb je via de website naar zo'n versie bijgewerkt, dan is de vorige versie vanzelf teruggezet. Heb je zo'n versie nieuw geïnstalleerd, voer de installatie dan opnieuw uit. Bijwerken via de website kan in dat geval niet, omdat de website niet start. (`1970bed`)
- Verwijderen op Ubuntu liet de firewallregel voor de webpoort staan. Die wordt nu ook weggehaald.
- Verwijderen op Windows liet VLC draaien. Nu stopt Kiosk Player VLC eerst netjes. Staat er nog een venster in de programmamap, dan geeft het script een duidelijke melding en ruimt het de rest toch op.
- Stonden een geplande wachtrij én de standaardwachtrij allebei op **één keer spelen**, dan speelden ze eindeloos om en om. Nu speelt er na afloop van beide niets meer, tot de regel opnieuw begint. (`73ca6b6`)

### Beveiliging

- Wijzig je het wachtwoord, dan worden alle andere browsers uitgelogd. Na deze update moet iedereen één keer opnieuw inloggen. (`73ca6b6`)
- Als VLC-commando zijn alleen nog `vlc` en `cvlc` toegestaan, op Windows ook het pad naar vlc.exe in een programmamap. Als extra opties zijn alleen VLC-opties met `--` toegestaan, zonder opties die andere programma's laden of bestanden wegschrijven. Zo kan de webinterface geen willekeurige programma's starten. (`73ca6b6`, `a21c426`)
- Updates via de website komen alleen uit de ingestelde GitHub-repository, en alleen van branches die daar echt bestaan. (`8fb2345`)

## [1.0] - 2026-11-22

Eerste versie. (`2d6be57`)

- Webinterface voor het scherm op een Ubuntu 24.04-kiosk, met de pagina's **Nu**, **Media**, **Wachtrijen**, **Planning** en **Instellingen**.
- Video's en afbeeldingen uploaden, met voorbeeldplaatjes en de duur.
- Wachtrijen met een vaste volgorde, een weergavetijd per afbeelding, en doorlopend herhalen of één keer spelen.
- Planning met regels per dag en tijd, eventueel binnen een periode, plus een standaardwachtrij.
- VLC bedienen: vorige, pauze, volgende, stop en herstart. Stopt VLC onverwacht, dan start Kiosk Player hem opnieuw.
- Installatie met `install.sh` als systemd-dienst, en verwijderen met `uninstall.sh`.

[2.1.0]: https://github.com/luukderooij/Kiosk-player/releases/tag/v2.1.0
[2.0.0]: https://github.com/luukderooij/Kiosk-player/releases/tag/v2.0.0
[1.0]: https://github.com/luukderooij/Kiosk-player/commit/2d6be57
