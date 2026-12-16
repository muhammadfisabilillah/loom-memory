# Demo assets

- `loom-demo.svg` — static terminal rendering of real Loom output
  (`status`, `ask`, `context`, `audit`) against the bundled demo store.
  Regenerate anytime:

  ```
  python scripts/make_demo_svg.py
  ```

  The script copies `data/loom.rl` to a temp store first; the committed
  demo store is never modified.

## Recording an animated GIF instead

Using the 60-second script in `../demo-script.md`:

```
asciinema rec --window-cols 110 --window-rows 26 loom-demo.cast
# ...run the commands from demo-script.md, then Ctrl-D...
asciinema convert -f gif loom-demo.cast loom-demo.gif   # needs asciinema-gif deps
```

or record the terminal with any screen recorder and trim to the same
command sequence. Keep the font at ~13px and the window near 110×26 so
captions stay readable on the website.
