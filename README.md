# Telegram AI chat bot — Neriel Bot v2.1

Bot na Telegram, ktorý chatuje po slovensky cez AI. Pamätá si kontext
rozhovoru, príkazy `/start`, `/help` a `/reset`.

## Čo vie v2.1

- Inline režim: v hociktorom chate napíš `@Neriel_bot <otázka>` a bot pošle AI odpoveď ako správu. Zapnuté musí byť v BotFather: `/mybots` → `@Neriel_bot` → Bot Settings → Inline Mode → Turn on. História inline dotazov sa drží pod tvojím user ID.

- Dlhodobá pamäť v SQLite (`bot.db`): čo o tebe vie, aj po reštarte. `zapamataj si, že ...`, `/pamat`, `/zabudni`
- Príkazy: `/vtip`, `/citat`, `/pocasi <mesto>`, `/obraz <čo>`, `/preklad <text>`, `/pripomen <minúty> <text>`, `/pamako`
- Skupiny: odpovedá len keď ho označíš `@Neriel_bot` alebo napíšeš `Neriel` na začiatok
- Anti-spam: max 10 správ za minútu na používateľa
- Admin: `/stats` pre `ADMIN_USER_IDS`
- Hlasové správy: zatiaľ len oznámi, že prepis nie je zapnutý

## 1. Vytvor bota v Telegrame

1. V Telegrame otvor **@BotFather**
2. Pošli `/newbot`
3. Vyber meno (napr. `Neriel`) a username (napr. `neriel_ai_bot` — musí končiť na `bot`)
4. BotFather ti dá token, vyzerá asi takto: `123456789:AAH...`

Token nikomu neukazuj a nedávaj ho do chatu — je to heslo k tvojmu botovi.

## 2. Získaj AI kľúč

Bot používa OpenAI-kompatibilné API, takže funguje s viacerými providermi:

| Provider | Base URL | Model (príklad) |
|---|---|---|
| Venice AI | `https://api.venice.ai/api/v1` | `llama-3.3-70b` |
| OpenAI | `https://api.openai.com/v1` | `gpt-4o-mini` |
| Ollama lokálne | `http://localhost:11434/v1` | `llama3.1` |

Kľúč pre Venice AI nájdeš vo svojom Venice účte v nastaveniach API.

## 3. Spustenie na počítači / serveri

```bash
pip install -r requirements.txt
cp .env.example .env
# vyplň v .env TELEGRAM_TOKEN a AI_API_KEY
python bot.py
```

Bot beží, kým beží ten príkaz. Keď ho vypneš, bot prestane odpovedať.

## 4. Nonstop prevádzka na Renderi (odporúčané, free tier)

1. Nahraj tento priečinok na GitHub (nový repozitár, napr. `neriel-bot`).
2. Na https://render.com sa prihlás (GitHub účtom) a daj **New → Background Worker**.
3. Vyber GitHub repozitár `neriel-bot`. Render sám nájde `render.yaml`.
4. V **Environment Variables** vyplň:
   - `TELEGRAM_TOKEN` — token od @BotFather
   - `AI_API_KEY` — Venice API kľúč
   - `ADMIN_USER_IDS` — tvoje Telegram ID (zistíš u @userinfobot), voliteľné
   - `AI_BASE_URL` a `AI_MODEL` sú už v `render.yaml` (Venice, llama-3.3-70b)
5. Daj **Deploy**. Bot beží nonstop, aj keď vypneš počítač.
6. Otestuj v Telegrame: `/start` u @Neriel_bot a inline v hociktorom chate: `@Neriel_bot povedz mi vtip`

Poznámka: Render free tier môže bota po nečinnosti uspať / reštartovať, prvá správa potom môže trvať pár sekúnd. Platený worker (od cca 7 $/mes.) beží bez spánku.

## 5. Bezpečnosť

- `ALLOWED_USER_IDS` v `.env` — ak tam dáš svoje Telegram ID, bot bude
  odpovedať len tebe. Svoje ID zistíš u bota **@userinfobot**.
- `.env` nikdy nedávaj na GitHub. V repozitári je `.env.example`, nie skutočný `.env`.
- Ak token unikne, u @BotFather daj `/revoke` a vygeneruj nový.

## Súbory

- `bot.py` — celý bot
- `requirements.txt` — Python závislosti
- `.env.example` — vzor nastavenia
