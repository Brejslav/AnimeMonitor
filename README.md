# AnimeMonitor

Moje appka na sledování release date nových sérií věcí, co sleduju.

Jednou týdně (pátek 12:00) bot projde můj seznam na AniListu, najde navazující série, filmy a spinoffy
(bez OVA a speciálů) a západní díla dohledá na TMDB. Výsledek ukáže appka na
**https://brejslav.github.io/AnimeMonitor/** a změny pošle na WhatsApp.

## Jak to funguje

| Soubor | Co dělá |
| --- | --- |
| `bot/monitor.py` | Bot: AniList + TMDB → `docs/data.json`, WhatsApp při změně |
| `docs/` | Appka (GitHub Pages): přehled, přepínače Sledovat a Priorita |
| `docs/settings.json` | Moje nastavení: sledované franšízy, priority, západní díla |
| `state/notified.json` | Co už bot hlásil, aby nepsal dvakrát totéž |
| `.github/workflows/monitor.yml` | Spouštění každý pátek ve 12:00 (a ručně tlačítkem) |

## Nastavení (jednou)

1. **GitHub Pages:** Settings → Pages → Source: *Deploy from a branch*, větev `main`, složka `/docs`.
2. **Secrets** (Settings → Secrets and variables → Actions):
   - `TMDB_TOKEN`: API Read Access Token z themoviedb.org
   - `CALLMEBOT_PHONE`: tvoje číslo s předvolbou, např. `+420123456789`
   - `CALLMEBOT_APIKEY`: klíč, který ti CallMeBot pošle na WhatsApp
3. **WhatsApp:** ulož si číslo CallMeBotu podle [návodu](https://www.callmebot.com/?p=5329)
   a pošli mu „I allow callmebot to send me messages“.
4. **První běh:** Actions → *Týdenní kontrola anime* → *Run workflow*.
5. **Přepínače v appce:** v appce klikni na ⚙ a vlož fine-grained token z GitHubu
   (jen pro tento repozitář, Contents: Read and write).

## Přidání západního díla

Do `docs/settings.json`, sekce `western`, přidej:

```json
{ "name": "Český název", "query": "Anglický název", "year": 2023, "tmdb_type": "tv", "seen": [1], "rating": 5 }
```

`tmdb_type` je `tv` pro seriál nebo `movie` pro film, `seen` jsou čísla zhlédnutých řad.
