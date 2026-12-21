# Coach Mike

A self-hosted AI endurance coach for cycling, running, swimming and triathlon. It reads your training from
[Intervals.icu](https://intervals.icu), plans your week with Claude, checks the plan against safety rules in code,
and puts the workouts on your Intervals.icu calendar (from where they can reach Zwift and your watch).

Everything personal (goals, availability, weight) lives in a profile file on your own machine, so anyone can run it.

The pitch page is in [docs/index.html](docs/index.html).

## Status: phase 1

| Phase | What | Status |
|---|---|---|
| 1 | Intervals.icu link, goals, weekly plan to your calendar, daily message, local web app | **done** |
| 2 | Sync loop, unplanned activity detection, re-planning, Discord bot | next |
| 3 | Zwift events and racing score, race swaps | |
| 4 | Event finder with drive radius, XP, quests, dashboard | |
| 5 | Run and swim plans in depth, brick sessions, triathlon periodisation | |

## Setup

You need Python 3.10+, an [Intervals.icu](https://intervals.icu) account with your rides, runs and swims in it
(link Zwift and your watch to Intervals.icu directly: activities that arrive through Strava can't be read through the API),
and a Claude API account at [platform.claude.com](https://platform.claude.com).

```powershell
python -m venv .venv
.\.venv\Scripts\activate          # macOS/Linux: source .venv/bin/activate
pip install -e ".[dev]"
copy .env.example .env             # then fill in the two keys
copy profiles\example.json profiles\me.json   # then make it yours
```

Your profile is a JSON file. In VS Code, every field gets autocomplete and a short explanation, thanks to
[profiles/profile.schema.json](profiles/profile.schema.json) (generated from `coach_mike/config.py`).

- **Intervals.icu API key:** Intervals.icu > Settings > Developer Settings.
- **Claude:** run `ant auth login` to sign in with your Claude Console account, or put an API key in `.env`.

## Use

### The app

```powershell
coach-mike serve --demo       # try it with made-up data: no keys needed, nothing sent anywhere
coach-mike serve              # your real data from Intervals.icu
```

This opens Coach Mike in your browser at `http://127.0.0.1:8765`. It runs on your own computer and only your
computer can open it. In the app you can:

- see your fitness, fatigue, form and weight, and the next 7 days on your calendar
- get today's message from Coach Mike
- make a plan for the coming days, see every workout as a chart, and send it to Intervals.icu
- see your goals and the last 6 weeks of training
- set when you can train (saved to your profile)

Stop it with Ctrl+C.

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
