# Týdenní AI kontrola (pro Claude)

Tuhle kontrolu spouští každý pátek ráno naplánovaná úloha v Claude (Mildovo předplatné Claude Pro),
hodinu před botem. Výsledek je jediný soubor `docs/ai.json`. Bot podle něj nehlásí sestřihy a nekánon
a appka u dílů ukazuje štítek od AI a tipy na chybějící navázání.

Piš česky, krátce a věcně. Nic jiného v repozitáři neměň.

## Postup

1. Vytvoř si pracovní větev z aktuálního `main`: `git fetch origin main && git checkout -B claude/ai-kontrola origin/main`.
2. Spusť `python bot/ai_todo.py > /tmp/todo.json` a přečti výstup:
   - `to_review`: díly, které AI ještě neposuzovala.
   - `franchises`: všechny franšízy, co Milda viděl a co v přehledu jsou.
   - `existing_suggestions`, `dismissed_suggestions`, `added_suggestions`: dřívější tipy.
3. **Posuď každý díl z `to_review`** a zapiš ho do `reviews` v `docs/ai.json` (klíč = `id`).
   Když si nejsi jistý, ověř to webovým vyhledáváním (AniList, MyAnimeList, Wikipedie, oficiální web).
   - `ok`: hlavní příběh, nová řada nebo film navazující na děj.
   - `spinoff`: samostatný vedlejší příběh, prequel nebo spin-off se stejným světem. Zůstává vidět.
   - `kompilace`: sestřih něčeho, co Milda neviděl. Zůstává vidět, appka ukáže `note`.
   - `sestrih`: sestřih, rekapitulace, kompilační film, „Memorial / Recap / Digest“ verze. Skryje se.
   - `nekanon`: nekánonický film nebo parodie, chibi/školní spin-off typu „Junior High“. Skryje se.
   - `note`: jedna krátká věta proč (appka ji ukazuje přímo u dílu, kromě verdiktu `ok`), např. „Sestřih 1. řady do filmu.“ nebo „Původní příběh mimo manga kánon.“.
   Filmy, které jsou jen sestřihem, ale mají nové scény, dej `sestrih` a nové scény zmiň v `note`.

   **Mildova pravidla (mají přednost):**
   - Sestřih skryj (`sestrih`) jen tehdy, když Milda viděl to, z čeho je sestříhaný (je v `seen` franšízy).
     Pokud zdroj neviděl, dej `kompilace`: díl zůstane vidět a appka u něj ukáže `note`, např.
     „Filmový sestřih 1. řady (díly 1–13); stačí vidět jedno z toho.“
   - Co Milda viděl nebo hodnotil, se nikdy neskrývá (to bot ani neposílá k posouzení).
   - Reboot, remake nebo nová verze příběhu (např. Rebuild of Evangelion) je něco nového: `spinoff`, zůstává vidět.
   - Samostatné kánonické filmy jsou `ok`. Skrývá se jen nekánon typu filmových vedlejších příběhů,
     parodií a chibi verzí (`nekanon`). OVA a speciály bot nehlásí vůbec.
4. **Hledej chybějící navázání** u každé franšízy z `franchises`, kde `watching` je `true`:
   nové řady, filmy nebo spin-offy, které vyšly nebo byly ohlášené, ale v `seen` ani `unseen` nejsou.
   Hlavně u děl ze zdroje `TMDB` (západní produkce, AniList je nezná) a u ohlášení, která
   databáze ještě nemají. OVA, speciály a krátké bonusy nehlásit. Každý nález přidej do `suggestions`:
   ```json
   {
     "id": "zaklinac-sireny-z-hlubin",
     "franchise_key": "tmdb-movie-666243",
     "franchise": "Zaklínač: Vlčí sen",
     "title": "Zaklínač: Sirény z hlubin",
     "note": "Animovaný film Netflixu z roku 2025, navazuje na svět Zaklínače.",
     "url": "https://www.themoviedb.org/movie/1203329",
     "add": { "tmdb_type": "movie", "tmdb_id": 1203329 }
   }
   ```
   - `id`: krátké, stálé, malými písmeny bez diakritiky. Tip se stejným `id` už nikdy nepřidávej znovu,
     ani když je v `dismissed_suggestions` nebo `added_suggestions`.
   - `add` jen s ověřeným id, appka pak umí tip jedním kliknutím přidat do sledování:
     - japonské anime z AniListu: `{ "anilist_id": 208192 }` (id ověř dotazem na graphql.anilist.co).
       Typicky jde o díla, která na AniListu odkazují na franšízu jen jedním směrem, takže je bot nenajde.
     - západní dílo z TMDB: `{ "tmdb_type": "movie", "tmdb_id": 1203329 }` (id ověř na themoviedb.org).
     Bez ověřeného id `add` vynech.
   - Dílo, které už je v přehledu pod jiným názvem, nepřidávej.
5. **Screenshoty z ČSFD** (`inbox_screenshots`): Milda je nahrává z appky. U každého obrázku (otevři ho
   nástrojem pro čtení souborů) zjisti název díla, rok a jeho hodnocení v hvězdičkách (0–5, „odpad!“ = 0).
   Najdi dílo na AniListu (dotaz na graphql.anilist.co, ověř rok a formát; seriál vs. film podle ČSFD).
   Když na AniListu není (západní produkce), najdi ho na TMDB a ověř `tmdb_id` na themoviedb.org.
   Zapiš do `inbox` v `docs/ai.json`:
   ```json
   { "file": "inbox/2026-12-16T11-30-00-000Z-ab12.png", "title": "Chainsaw Man – The Movie: Reze Arc",
     "stars": 4, "anilist_id": 171627 }
   ```
   - západní dílo místo `anilist_id`: `"tmdb_type": "tv"` nebo `"movie"`, `"tmdb_id"`, `"year"` a u seriálu
     `"seasons": [1]` (které řady hodnotil, když to ze screenshotu jde poznat, jinak `[1]`).
   - `stars` je 0.5–5 po půlkách; půlhvězdy nezaokrouhluj (4,5 na ČSFD → `4.5`, na AniListu 9 z 10).
     Hodnocení 0 hvězd (odpad) zapiš jako 1.
   - Když si nejsi jistý dílem nebo hodnocením, zapiš `"unclear": true` a do `"note"` co chybí.
     Bot pak pošle Mildovi dotaz a obrázek nechá na příště.
   - Do repozitáře kvůli tomu nic jiného neukládej, obrázky smaže bot po zapsání.
   - Z `inbox` vyhoď položky, jejichž obrázek už v `inbox_screenshots` není (bot je zpracoval).
6. **Očekávám** (`waiting`): anime, na která Milda čeká. U každého, kde `exact` je `false` a ještě nevyšlo,
   hledej na webu, jestli už je oznámené přesnější datum (oficiální web, Anime News Network, Crunchyroll).
   Najdeš-li přesnější údaj než `date`, zapiš ho do `waiting` v `docs/ai.json` (klíč = `id`):
   ```json
   "wait-eleceed": { "date": "4. 7. 2027", "note": "Datum oznámil oficiální web.", "url": "https://…" }
   ```
   - `date`: přesné datum přesně ve tvaru `d. m. rrrr`, jinak přibližně („červenec 2027“, „léto 2027“).
   - `url` je zdroj a je povinná. Neověřené odhady a spekulace nezapisuj.
   - Položky, u kterých je už `exact` `true`, nebo které v `waiting` z výstupu nejsou, z `ai.json` vyhoď.
7. Tipy z `existing_suggestions` nech v souboru, pokud nejsou zastaralé. Hodnocení z `reviews` neměň,
   leda by bylo zjevně špatně.
8. Nastav `"updated"` na dnešní datum a čas v UTC (ISO 8601) a spusť `python bot/ai_todo.py --check`.
   Opravuj, dokud nevypíše `OK`.
9. Ulož jen `docs/ai.json`: `git add docs/ai.json && git commit -m "AI kontrola: <datum>"`
   a pošli ho na větev `claude/ai-kontrola`: `git push -f origin claude/ai-kontrola`. Do `main` nic neposílej.
   Pak spusť páteční běh bota, ať nečeká na plánovač GitHubu:
   `gh api -X POST repos/Brejslav/AnimeMonitor/actions/workflows/monitor.yml/dispatches -f ref=main`.
   Bot si soubor z větve `claude/ai-kontrola` vezme sám a pošle Mildovi zprávu.
10. Na závěr napiš krátké shrnutí: kolik dílů jsi posoudil, co se skrylo, jaké jsou nové tipy, co jsi přečetl ze screenshotů
    a co je nového u očekávaných anime.

## Tvar souboru `docs/ai.json`

```json
{
  "updated": "2026-12-18T10:00Z",
  "reviews": {
    "al-165253": { "title": "BOCCHI THE ROCK! Recap Part 1", "verdict": "sestrih", "note": "Sestřih 1. řady." }
  },
  "suggestions": [],
  "waiting": {},
  "inbox": []
}
```
