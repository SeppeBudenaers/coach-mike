# Helping out

You don't need to code. The most useful thing you can do is [open an issue](https://github.com/SeppeBudenaers/coach-mike/issues/new/choose)
about something I missed: a sport I don't do, gear I don't own, a goal I never thought of.

## Changing the code

1. For anything bigger than a small fix, open an issue first so we agree on the idea.
2. Set up as described under [For developers](README.md#for-developers). `coach-mike serve --demo` runs on made-up data.
3. Run `pytest`. The tests need no keys or internet.
4. Open a pull request that says what changed and why.

Good to know:

- Your keys (`.env`), profile (`profiles/me.json`) and activities (`data/`) are ignored by Git. Keep it that way, and don't
  use real people's training data in tests or screenshots.
- The dashboard only reads from Intervals.icu. Anything that writes to a calendar belongs to the coach, and its safety limits
  are in `coach_mike/rules.py`, not in the AI prompt.
- New kinds of goals go in `KINDS` in `coach_mike/goals.py`; the menus follow from it.
