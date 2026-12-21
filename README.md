# Coach Mike

A self-hosted AI endurance coach for cycling, running, swimming and triathlon. It reads your training from
[Intervals.icu](https://intervals.icu), plans your week with Claude, checks the plan against safety rules in code,
and puts the workouts on your Intervals.icu calendar (from where they can reach Zwift and your watch).

Everything personal (goals, availability, weight) lives in a profile file on your own machine, so anyone can run it.

The pitch page is in [docs/index.html](docs/index.html).

## Status: phase 2

| Phase | What | Status |
|---|---|---|
| 1 | Intervals.icu link, goals, weekly plan to your calendar, daily message, local web app | **done** |
| 2 | Sync loop, unplanned activity detection, re-planning, Discord bot | sync and re-planning **done**, Discord next |
| 3 | Zwift events and racing score, race swaps | |
| 4 | Event finder with drive radius, XP, quests, dashboard | |
| 5 | Run and swim plans in depth, brick sessions, triathlon periodisation | |

## Get started (no code needed)

1. Install [Python 3.10 or newer](https://www.python.org/downloads/). On Windows, tick **Add python.exe to PATH**.
2. Download this project: the green **Code** button on GitHub > **Download ZIP**, then unzip it.
3. Double-click **Start Coach Mike.bat** (Windows) or **start-coach-mike.command** (Mac).
   The first start takes about a minute to set things up. Coach Mike then opens in your browser.
4. Everything else happens in the app, under **Settings**:
   - **Connections:** paste your Intervals.icu API key (intervals.icu > Settings > Developer Settings) and your
     Claude API key ([platform.claude.com](https://platform.claude.com) > API keys), test them, and switch from
     demo data to your own.
   - **About you:** name, language and notes, plus your numbers (weight, height, FTP, heart rates, threshold
     paces). These are filled in from Intervals.icu; type a value only to override it.
   - **Training time:** which sports, and how many minutes you can train each day.
   - **Coach:** the coach engine, calendar management, and which Claude model does which job.
   - Goals are on the **Goals** page.

Settings save themselves as you change them.

### Coach engine

- **Rules:** free, no AI. Plans from your training time, goals and fitness with fixed rules.
- **Claude Code:** uses your Claude Pro or Max subscription at no extra cost. Install it once (Windows PowerShell:
  `irm https://claude.ai/install.ps1 | iex`, Mac: `curl -fsSL https://claude.ai/install.sh | bash`), run `claude`
  once to sign in, then restart Coach Mike.
- **Claude API key:** pay per use, about $3–5 a month. A Pro or Max subscription doesn't include API use.

### Let Coach Mike manage your calendar

Turn this on under **Settings → Coach** and Coach Mike runs your calendar while the app is running:

- it keeps the coming week planned and puts every session straight on your Intervals.icu calendar (no send button)
- it removes other planned workouts from tomorrow on, after saving a copy; notes, races and finished activities stay
- it re-plans a couple of minutes after you change your goals, training time or numbers
- every 15 minutes it looks for training that wasn't planned (a race, an extra ride). It drops the planned session
  the activity covered, or counts it as extra load, and updates the days from tomorrow on
- on the **Plan** page you can tell it what you don't like about the week ("Thursday is too hard"); it revises that week's plan and keeps the rest (feedback isn't carried over to later weeks)
- **Turn off and bring back my own workouts** removes Coach Mike's future sessions and restores everything it removed

Demo mode has its own separate state, so trying things in demo never touches your real calendar.

Until you connect Intervals.icu, the app runs on made-up demo data with a rule-based coach, so you can try
everything for free.

Link Zwift and your watch to Intervals.icu directly: activities that arrive there through Strava can't be read
through its API.

The app runs only on your own computer at `http://127.0.0.1:8765`; nothing else can open it. Your keys are kept in
the `.env` file in the Coach Mike folder and your settings in `profiles/me.json`; neither is ever uploaded.
Close the window to stop Coach Mike. Starting it twice just opens the copy that's already running.

## In the app

- **Home:** fitness, fatigue, form and weight, today's message, the next 7 days on your calendar
- **Plan:** plan the coming days, see every workout as a chart, check it against the safety rules, send it to Intervals.icu
- **Goals:** add, edit and delete goals
- **Training:** the last 6 weeks by sport and your last 7 days
- **Settings:** connections, about you and your numbers, training time, coach

## For developers

```powershell
python -m venv .venv
.\.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
coach-mike serve                   # the app (add --demo to force demo data)
pytest
```

Profiles are JSON; [profiles/profile.schema.json](profiles/profile.schema.json), generated from
`coach_mike/config.py`, gives autocomplete in VS Code.

### The command line

```powershell
coach-mike status             # fitness, fatigue, last 7 days, goals, what's planned (free, no AI)
coach-mike plan               # plan next Monday to Sunday; shows it, sends nothing
coach-mike plan --push        # same, and puts the workouts on your Intervals.icu calendar
coach-mike plan --start 2027-01-06 --days 5
coach-mike push data\plan-2027-01-04.json   # push a saved plan without asking Claude again
coach-mike today              # today's message from Coach Mike
```

Pushing a plan first removes workouts Coach Mike created earlier in that window. Anything you added yourself, and
anything other apps created, is left alone.

## How it keeps you safe

Claude proposes a plan; code decides whether it's acceptable (`coach_mike/rules.py`). A plan is rejected when it:

- puts training on a rest day or over the minutes you have that day, or over your weekly hours
- has more than 3 hard days, or two hard days in a row
- spends more than 20% of the time at threshold or above
- raises weekly training load more than 10% above your recent 4-week average
- uses a sport you didn't enable or a goal that doesn't exist

If the first plan breaks a rule, Claude gets the exact problems and one chance to fix them. If it still fails, nothing
is pushed. Weight goals are planned at 0.3-0.5 kg a week at most, and a target below a BMI of 18.5 gets a warning.

Coach Mike is not a doctor. For pain, illness or injury, see a professional.

## Cost

`status` is free. `plan` and `today` call Claude. With the default model (Claude Opus 5.5), expect roughly
$0.10-0.40 per weekly plan and about $0.05 per daily message, so about $3-5 a month with daily use. These are
estimates; the Claude Console shows your real usage. Change the models per task in your
profile (`models.plan`, `models.daily`), for example to `claude-sonnet-5-5` to lower that further.

The requests use Anthropic's server-side refusal fallback (`fallbacks: "default"`), which lets another model finish
the request if the first one declines it.

## Notes and limits

- Workout text for rides (`- 10m 60%`, `3x` repeats) follows the format Intervals.icu documents. The heart-rate
  (`% LTHR`) and pace (`% Pace`) suffixes for runs and swims follow the same pattern; check the first ones on your
  calendar after pushing.
- Training load per workout is an estimate (hours x intensity² x 100).
- Intervals.icu allows 5,000 API calls a day per key; Coach Mike uses a handful per command.

## Development

```powershell
pytest
```

Tests use fake Intervals.icu and Claude clients, so they need no keys and cost nothing.

## License

MIT
