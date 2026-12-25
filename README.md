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
| `docs/ai.json` | Týdenní AI kontrola: štítky sestřih/nekánon/spin-off a tipy na chybějící navázání |
| `ai/INSTRUKCE.md` | Postup pro AI kontrolu (naplánovaná úloha v Claude, pátek 11:00) |
| `bot/ai_todo.py` | Pomocník pro AI kontrolu: co posoudit, kontrola souboru `docs/ai.json` |
| `state/changes.json` | Kdy se který díl naposledy změnil (pro svítící tečky v appce) |
| `bot/daily.py` + `.github/workflows/daily.yml` | Každý den v 9:00: „Dnes vychází…“ na WhatsApp: začátek nové série, premiéra filmu nebo film na VOD |
| `state/released.json` | Co už denní upozornění hlásilo |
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

## AI kontrola

Každý pátek v 11:00 (hodinu před botem) spustí naplánovaná úloha v Claude kontrolu podle
`ai/INSTRUKCE.md`. Výsledek pošle do větve `claude/ai-kontrola` a bot si ho při běhu převezme do `docs/ai.json`.

- Sestřihy a nekánon se samy skryjí a bot o nich nepíše. V appce je najdeš pod „Skryté“ a tlačítkem *vrátit* je ukážeš.
- Tipy na chybějící navázání jsou v kartě franšízy. *Přidat* ho dá do sledování, *nezajímá* ho schová natrvalo.
- U dílů, které AI označila, je přímo vidět proč (např. „Kinosestřih 1. řady“). Sestřih něčeho, co jsi neviděl, zůstává vidět s poznámkou.
- Svítící tečka u franšízy, složky a dílu znamená změnu od tvé poslední návštěvy (kromě „Viděl jsem“). Rozkliknutím složky zhasne.
  Co jsi už viděl, si pamatuje každý prohlížeč zvlášť.

## Očekávám

Záložka **Očekávám** hlídá anime, na která čekáš. Napiš název, vyber ho z nabídky AniListu, nebo přidej jen název
(bot ho každý týden zkusí dohledat). Každý pátek se zkontroluje datum; když ho AniList přesně nezná, hledá ho AI
kontrola na webu. Změna data přijde v pátečním přehledu a v den vydání přijde zpráva. Ukládá se do `waiting`
v `docs/settings.json`.

## Přidání zhlédnutého díla

V appce tlačítko **+ Viděl jsem**:

- **Anime (AniList):** najdi název, klikni hvězdičky a Uložit. Zapíše se hned na AniList (jednou se přihlas v ⚙).
- **Západní (TMDB):** totéž pro díla mimo AniList, uloží se do `western` (potřebuje token z TMDB v ⚙).
- **Screenshot z ČSFD:** nahraj screenshot hodnocení. V pátek ho přečte AI kontrola a bot (`bot/inbox.py`)
  zapíše hodnocení na AniList nebo do západních děl. Pro AniList potřebuje secret `ANILIST_TOKEN` (návod v ⚙).
