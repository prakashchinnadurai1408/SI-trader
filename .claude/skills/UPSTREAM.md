# Day-trader skill pack provenance

The eleven `trader-*` directories were imported from
[Jakeschincariol/day-trader-skill](https://github.com/Jakeschincariol/day-trader-skill),
pack version 2.0.0, in SI-Trader commit `1ab2027`.

Copyright (c) 2026 Jake Schincariol. The upstream MIT notice is preserved in
[LICENSE](LICENSE). It covers the imported skill pack; the other SI-Trader files
retain their own licensing.

SI-Trader embeds the pack in `.claude/skills/`. Its test loader and plugin
manifest use that layout. This optional Claude Code/CLI integration includes
US-market examples and USD risk settings. Runtime state under `trader/` is
ignored by Git. Importing the scripts does not place broker orders.
