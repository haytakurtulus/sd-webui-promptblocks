"""Text of the tab's "How it works" accordion."""
from ..subs import MAX_SUBS, NEW_ROW_MODE

CHEAT_SHEET = f"""\
**In the prompt**
- `~name` inserts a block's text (plus its sub-blocks and its LoRA).
- `%Category` inserts one random active block of that category.
- `%Category?30` does the same with a 30% chance (0–100), otherwise nothing. A picked block whose *Slot (block)*
  is set takes that slot, like a `~name` call; if the slot is already taken, the picked block is skipped.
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

**Forge Couple regions**
- You need the Forge Couple extension in **Basic** mode. Turn on *Forge Couple integration* in
  *Settings → PromptBlocks*.
- Forge Couple cuts the prompt into lines. By default, each new line is a new line for Couple.
  If you set another *Separator* in Couple (e.g. `COUPLE`), only that word starts a new line.
- With *Global Effect* = First Line (or Last Line), that line is the background. It is used for the whole image.
- The other lines are the regions: left to right with Horizontal, top to bottom with Vertical.
- Each line gets its own random picks. Slots and bans also work per line. The background line's picks and bans
  count for every region.

**Region lines from blocks**
- A block can have several lines, for example: scene, character 1, character 2. Then this one block makes all the
  lines. So `~Duel` or `%PCouple` can make the whole picture.
- Under the Text box, the tab shows a warning: *Creates N Forge Couple region lines*.
- The preview shows the *Background* line and the *Region 1, 2, …* lines.
- Text **before** the block goes into the block's **first** line. Text **after** the block goes into its **last** line.
  - Good: `~Quality, ~Duel`. The quality tags go into the background line.
  - Careful: `~Duel, %PAmbiance`. The ambiance goes into the last region only.
  - Tip: put shared tags before the block, or into the block's first line.

**ADetailer per face** (Horizontal only, with a face or person model)
- Face 1 (left) gets Region 1's ADetailer text. Face 2 gets Region 2's, and so on.
- If the ADetailer prompt is empty, each face gets its own automatic prompt.
- Set *Settings → ADetailer → Sort bounding boxes by* to *Position (left to right)*. Otherwise faces may get the
  wrong text.

**Examples** (added on the first start): the `PCouple` category has `Duel`, `CafeFriends`, `BackToBack`, `Trio`
and `SkyAndLake`. Try `~Quality, %PCouple` as the prompt and `~NegBase` as the negative prompt.

**Forge Couple** panel (per block)
- Where: under Search, in the left column. Turn on *Forge Couple integration* in Settings first.
- When it shows: the block's category is in *Settings → PromptBlocks → Categories with Forge Couple settings*,
  or the block already has a setting.
- Modes: **On** = turns Couple on for this Generate (Basic mode, with this block's Tile Direction, Global Effect
  and Global Effect Weight). **Off** = turns Couple off. **Leave** (default) = uses the Forge Couple panel as is.
- Only one decision per Generate. It comes from the first image. So keep Couple poses in their own category
  (e.g. `PPoseCouple`, not mixed with one-person poses in `PPose`).
- If your prompt already has its own Couple lines, the block setting is not used. You control Couple by hand then.
- If two blocks say On with different settings, the first block wins. The console shows a warning.

**Forge Couple limits** (what does NOT work)
- **Basic mode only.** In *Advanced* or *Mask* mode, PromptBlocks makes no regions. Blocks are picked once for the
  whole prompt. They are not matched to the boxes or masks you made.
- If Couple is already on in Advanced or Mask mode, a block's On will not change it. If Couple is off, On turns it
  on in Basic mode.
- *Tile* mode: block settings are not used.
- **Regions do not know each other.** The same block can be picked in two regions. For example, `%PCharacter`
  twice can give the same character. Bans and slots also work only inside one region. If it matters, write a fixed
  `~name` in each region.
- **Too few lines.** Couple needs 2 lines, or 3 with a Global Effect line. With fewer lines, a block's On is not
  used (you get a warning). This way Couple does not stop the Generate.
- **Batch size > 1.** Couple uses only the first prompt of the batch for its regions. Images 2, 3, … may not match.
- **Vertical.** No ADetailer per face. Every face gets all the ADetailer texts.
- **Couple's Common Prompts.** Keep each definition on one line. Otherwise the regions move.
- The console warns about most of these cases (once per session).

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
