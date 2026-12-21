"""Text of the tab's "How it works" accordion."""
from ..subs import MAX_SUBS, NEW_ROW_MODE

CHEAT_SHEET = f"""\
**In the prompt**
- `~name` inserts a block's text (plus its sub-blocks and its LoRA).
- `%Category` inserts one random active block of that category.
- `%Category?30` does the same with a 30% chance (0–100), otherwise nothing. A drawn block whose *Slot (block)*
  is set takes that slot, like a `~name` call; if the slot is already taken, the drawn block is skipped.
  Other numbers (`?05`, `?150`, `?30.5`) are left in the prompt as is, with a warning in the preview.
- `~name.sub` inserts only that sub-block's text. `~name*slot` inserts one random sub-block from that slot.

**Sub-block modes** (added after the block text, in row order; up to {MAX_SUBS} sub-blocks per block)
- **Include**: always added. **Exclude**: only via `~name.sub`. **Random**: added 50% of the time by default.
- **%** column: the chance of a Random sub-block in percent (1–100, default 50); ignored for Include / Exclude.
- A new row starts as {NEW_ROW_MODE.capitalize()}.
- An Exclude row is shown dimmed; the % box is dimmed unless the row is Random.

**Slots** (e.g. `outfit`): of one block's sub-blocks sharing a slot, at most one is added (picked randomly).
If the prompt itself calls something in that slot (`~name.sub`, `~name*slot`, or a block whose own
*Slot (block)* is set), automatically added sub-blocks in that slot are skipped
(a block's own `~name` call does not skip its own sub-blocks).

**LoRA**: added once whenever this block or one of its sub-blocks is used.

**ADetailer** (tabs 1st–4th): whenever this block is used in an image, its text for tab *k* is added to
ADetailer's own prompt of tab *k* (to every `[SEP]` part; an empty ADetailer prompt means the main
prompt). `%Category` in it gives the same block as the main prompt picked. No block LoRA is added there.
Switch it off with *Add ADetailer text* in the PromptBlocks accordion.

**Keep main LoRAs in ADetailer** (PromptBlocks accordion, on by default): Forge reloads (re-merges) the LoRAs
whenever a pass uses a different LoRA list (names, weights or order): slower, with big RAM spikes, twice per
image (main → ADetailer → next image). With the box on, every `<lora:…>` / `<lyco:…>` tag in ADetailer's
prompts (block ADetailer texts included) is removed and the main prompt's LoRA tags (block LoRAs included,
same order and weights) are appended instead, so ADetailer runs with exactly the LoRAs already loaded.
- A LoRA written only in an ADetailer prompt does not run; its trigger words there work only through a LoRA
  the main prompt already loads. A main prompt without LoRAs leaves ADetailer without LoRAs.
- LoRA tags in ADetailer texts are still harmless: they are used as written when the box is off.
- Box off: ADetailer uses its own LoRA tags; if they differ from the main prompt's, Forge re-merges.
- Left alone: `[SKIP]` parts, negative prompts and ADetailer tabs with their own checkpoint. It also works
  for prompts without any block. (Batch size > 1: the batch's first prompt is used, as Forge loads that one;
  with Hires. fix its hires prompt.)

**Random pick settings**: Weight = relative chance in `%Category` picks (1 = normal);
inactive blocks are left out of `%Category` picks (`~name` still works).
**Bans** (also there): blocks (`~name`) or whole categories (`%Category`) that must not be used in a
prompt together with this block, comma separated, e.g. `~happy, %PEmotion`. When this block is used, a
banned block is left out of `%Category` picks (another block of the category is picked), and banned calls
(`~happy`, `%PEmotion`, `~happy.sub`, a block of a banned category) give nothing. A block is never banned
by its own bans. The preview lists what a ban changed (⛔ lines). A banned block adds no LoRA and no
ADetailer text.

**Forge Couple regions** (needs the Forge Couple extension in **Basic** mode and *Settings → PromptBlocks* →
*Forge Couple integration* on): Forge Couple cuts the final prompt into lines at its *Separator* (default: a new
line). With *Global Effect* = First Line / Last Line that line is the background shared by every region; the other
lines are the regions (left to right with Horizontal, top to bottom with Vertical). PromptBlocks expands every line
on its own: each region gets its own `%Category` picks, slots and bans; the background line's picks and bans apply
to every region.
- **Region lines from blocks**: a block text with several lines (e.g. scene / character 1 / character 2) creates
  those lines itself, so one `~Duel` or `%PCouple` carries the whole composition. Under the Text box the tab warns
  *Creates N Forge Couple region lines*; the preview shows the *Background* and *Region 1…n* lines.
- Block texts are cut exactly like the prompt: only at Couple's active Separator. With another separator (e.g.
  `COUPLE` or `---`) new lines in block texts are plain text and only that separator starts a line.
- In a one-line prompt, text **before** a multi-line block joins its **first** line and text **after** it joins its
  **last** line: `~Quality, ~Duel` puts the quality tags into the background line, but `~Duel, %PAmbiance` adds the
  ambiance to the last region only. Put shared tags before the block (or into the block's first line).
- **ADetailer per face** (Horizontal + a face / person model): the *k*-th face from the left gets region *k*'s
  block ADetailer texts (its own `[SEP]` part); an empty ADetailer prompt becomes one automatic prompt per face.
  Set *Settings → ADetailer → Sort bounding boxes by* to *Position (left to right)*.
- Examples (first start): the `PCouple` category (`Duel`, `CafeFriends`, `BackToBack`, `Trio`, `SkyAndLake`).
  Try `~Quality, %PCouple` as the prompt and `~NegBase` as the negative prompt.

**Forge Couple** panel (under Search in the left column; shown for the categories listed in *Settings →
PromptBlocks* → *Categories with Forge Couple settings*, for a block that already has a setting, or while Mode is not
Leave; needs *Forge Couple integration* on): **On** = when this block is used, Forge Couple is switched on for that
Generate (Basic mode, with this Tile Direction, Global Effect and Global Effect Weight); **Off** = switched off;
**Leave** (default) = the Forge Couple panel decides. One decision per Generate, made from its first image, so keep
Couple poses in their own category (e.g. `PPose` / `PPoseCouple`) instead of mixing them with single-subject poses.
Ignored when the prompt itself already has Couple lines (you set Couple by hand then). If several used blocks say
On with different settings, the first one wins (console warning).

**Forge Couple limits** (what does NOT work; the console names most of these cases once per session)
- **Basic mode only.** In *Advanced* or *Mask* mode there are no PromptBlocks regions: blocks are picked once for
  the whole prompt, and nothing is matched to the boxes / masks you drew. A block's *On* does not turn an enabled
  Advanced / Mask panel into Basic (a disabled panel is switched on in Basic). *Tile* mode: block settings ignored.
- **Regions do not know each other**: the same block can be drawn in two regions (`%PCharacter` twice may give the
  same character), and bans / slots do not cross regions. Write a fixed `~name` per region when it matters.
- **Too few lines**: Couple needs 2 lines (3 with a Global Effect line). With fewer, a block's *On* is not applied
  (warning), so Couple does not stop the Generate.
- **Batch size > 1**: Couple uses only the batch's first prompt for its regions; images 2+ may not match their
  lines. **Vertical**: no per-face ADetailer (every face gets all ADetailer texts).
- **Couple's Common Prompts**: keep each definition on one line, or the regions shift.

**Saving**: Save (top, or the floating button at the bottom right) or **Ctrl+S** / **Ctrl+Enter** inside
this tab. Opening another block (click its tile) or pressing *New* first saves a modified form; a form
that cannot be saved (e.g. empty Text) stays open with the error. *Reload* discards the changes and shows
the saved version again. A changed Name saves a new block (the original stays). *New* clears the form;
*Duplicate* (under *More actions* → *Block*) keeps the form under a new name. Rename / Delete act on the block
shown as *Editing* above the form (not on the Name field).

**Browser** (left): filter by category (the counts show blocks, and active blocks when some are off),
click a tile to open that block. **Search** looks into the name and the content (text, LoRA, slot,
sub-block names / texts / slots, ADetailer texts, bans); several words must all be found; name matches
come first. Quick filters in the search box, combinable with words: `:off` (or `:inactive`), `:on`
(or `:active`), `:thumb`, `:nothumb`, `:bans`, `:subs`, `:lora`, `:ad` (has ADetailer text),
`:weight` (weight is not 1), `:weight>5`, `:weight<1`, `:weight=2`, `:weight>=0.5`, `:weight<=3`
(compare the weight; no spaces inside; a malformed one is searched as plain text).
Tiles marked *(off)* are inactive blocks (shown dimmed); hover a tile for a summary of the block.
*Enable shown* / *Disable shown* act on every block listed in the browser, i.e. on what the current
search + category filter shows (content matches included).
**Weights** (below the browser) shows the base `%Category` chances of one category as a chart (read-only):
every block whose weight is not 1 has its own slice, all others are the grey one (click it to list them).
Its filter box (e.g. `>5`, `<=0.5`, `=1`) shows only the matching blocks; their percents stay the real
chances in the category, and a line says how many blocks are shown and their share of the picks.

**Create from LoRA** (right column): pick a LoRA file (↻ re-reads the folder; *(used)* = a block uses it) to
preview a draft: guessed kind and category, Name, Text, ⚠ notes. Only local files are read, never the network:
`<file>.civitai.info` (Civitai Helper: name, kind tags, trigger words), Forge's `<file>.json` (activation text,
preferred weight), the training tags in the file header (only when there are no trigger words) and the preview
image (→ Thumbnail). *Put into form* fills the form with a NEW block (a modified form is saved first, as with
*New*): every trigger entry on its own line, the LoRA field `<lora:file:weight>`, no sub-blocks. Nothing is saved
until Save; while the form holds an unsaved draft (⚙ line), switching block, *New* or another Put is refused:
Save keeps it, *Reload* discards it.

**LoRA drafts** (top of that box): LoRA files that no block uses wait here. Scans only at Forge start, tab open,
Refresh and ↻. The first scan asks once: *Add them as drafts* or *Only LoRAs added from now on*
(undo: *Ask the first-scan question again*). Click a tile to preview it, then *Put into form*; *Open next* opens
the newest draft.
*Dismiss* (the selected LoRA) / *Dismiss all shown* hide drafts; *Show dismissed* + *Restore* bring one back.
LoRAs without `.civitai.info` wait under *Waiting for info* (not counted in the tab title's number). A LoRA
leaves the inbox once a saved block uses it. Stored in `data/lora_drafts.json`, never in blocks.json.

**Civitai buttons** (under the LoRA box): one per LoRA the form uses (unsaved edits included): the LoRA's
Civitai page (from `.civitai.info`), else a Civitai search for the file name; a disabled button = no such LoRA
file. Nothing is sent until you click.
"""
