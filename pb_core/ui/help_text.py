"""Text of the tab's "How it works" accordion."""
from ..subs import MAX_SUBS, NEW_ROW_MODE

CHEAT_SHEET = f"""\
**In the prompt**
- `~name` adds a block's text. Its sub-blocks and its LoRA are added too.
- `%Category` adds one random active block of that category.
- `%Category?30` does the same with a 30% chance (0–100). Otherwise it adds nothing.
  - If the picked block has a *Slot (block)*, it takes that slot, like a `~name` call. If the slot is already
    taken, the picked block is skipped.
  - Other numbers (`?05`, `?150`, `?30.5`) stay in the prompt as they are. The preview shows a warning.
- `~name.sub` adds only that sub-block's text.
- `~name*slot` adds one random sub-block from that slot.

**Sub-block modes** (up to {MAX_SUBS} sub-blocks per block)
- Sub-blocks are added after the block text, in row order.
- **Include**: always added.
- **Exclude**: added only when you write `~name.sub`.
- **Random**: added 50% of the time by default.
- **%** column: the chance of a Random sub-block (1–100, default 50). Include and Exclude rows ignore it.
- A new row starts as {NEW_ROW_MODE.capitalize()}.
- Exclude rows are shown dimmed. The % box is dimmed unless the row is Random.

**Slots** (e.g. `outfit`)
- If several sub-blocks of one block have the same slot, at most one of them is added (picked randomly).
- If the prompt itself already uses that slot, the automatic sub-blocks of that slot are skipped. The prompt uses
  a slot with `~name.sub`, `~name*slot`, or a block whose own *Slot (block)* is set.
- A block's own `~name` call does not skip its own sub-blocks.

**LoRA**: added once when this block or one of its sub-blocks is used.

**ADetailer** (tabs 1st–4th)
- When this block is used in an image, its text for tab 1 is added to ADetailer's prompt of tab 1 (tab 2 to
  tab 2, and so on).
- It is added to every `[SEP]` part. An empty ADetailer prompt means "use the main prompt".
- `%Category` in this text gives the same block as in the main prompt.
- No block LoRA is added here.
- To switch it off, untick *Add ADetailer text* in the PromptBlocks accordion.

**Keep main LoRAs in ADetailer** (PromptBlocks accordion, on by default)
- Why: Forge loads the LoRAs again (re-merges them) when a pass uses a different LoRA list. Different means other
  names, weights or order. This is slow, needs a lot of RAM, and happens twice per image
  (main → ADetailer → next image).
- What it does: it removes every `<lora:…>` / `<lyco:…>` tag from ADetailer's prompts. Then it adds the main
  prompt's LoRA tags, in the same order and with the same weights. So ADetailer uses the LoRAs that are
  already loaded.
- A LoRA written only in an ADetailer prompt does not run. Its trigger words work only if the main prompt loads
  that LoRA. A main prompt without LoRAs means ADetailer has no LoRAs.
- LoRA tags in ADetailer texts do no harm. When the box is off, they are used as written.
- Box off: ADetailer uses its own LoRA tags. If they differ from the main prompt's, Forge re-merges.
- Not changed: `[SKIP]` parts, negative prompts, and ADetailer tabs with their own checkpoint.
- It also works for prompts without any block.
- Batch size > 1: the first prompt of the batch is used, because Forge loads that one. With Hires. fix, its
  hires prompt is used.

**Random pick settings**
- **Weight**: how often this block is picked by `%Category`. 1 = normal, 2 = twice as often.
- **Active**: inactive blocks are never picked by `%Category`. `~name` still works.

**Bans** (also in Random pick settings)
- Blocks (`~name`) or whole categories (`%Category`) that must not be used together with this block.
  Comma separated, e.g. `~happy, %PEmotion`.
- When this block is used:
  - a banned block is not picked by `%Category`. Another block of that category is picked instead.
  - banned calls (`~happy`, `%PEmotion`, `~happy.sub`, a block of a banned category) add nothing.
- A block is never banned by its own bans.
- The preview shows what a ban changed (⛔ lines).
- A banned block adds no LoRA and no ADetailer text.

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

**Examples** (added on the first start): the `PCouple` category has 18 ready scenes, like `Duel`, `HeroParty` and
`Palace`.
- Try `%PCouple` as the prompt and `~NegBase` as the negative prompt. Quality tags are already inside.
- These blocks need the Forge Couple extension, and *Forge Couple integration* must be on in *Settings → PromptBlocks*
  (it is off by default). Without them, all characters mix into one prompt and the image looks bad.

**Forge Couple** panel (per block)
- Where: under Search, in the left column. Turn on *Forge Couple integration* in Settings first.
- When it shows: the block's category is in *Settings → PromptBlocks → Categories with Forge Couple settings*,
  or the block already has a setting. Put a comma between category names, e.g. `PCouple, PPoseCouple`.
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

**Saving**
- Save: the button at the top, the floating button at the bottom right, or **Ctrl+S** / **Ctrl+Enter** in this tab.
- When you open another block (click its tile) or press *New*, a changed form is saved first.
- If the form cannot be saved (e.g. empty Text), it stays open and shows the error.
- *Reload* throws away your changes and shows the saved version again.
- If you change the Name, Save makes a new block. The old block stays.
- *New* clears the form. *Duplicate* (*More actions* → *Block*) keeps the form and gives it a new name. Press Save to
  keep the copy.
- Rename and Delete act on the block shown as *Editing* above the form, not on the Name field.

**Browser** (left column)
- Pick a category to filter. The numbers show how many blocks there are (and how many are active, if some are off).
- Click a tile to open that block. Hover a tile to see a short summary.
- Tiles marked *(off)* are inactive blocks. They are shown dimmed.
- **Search** looks in the name and the content: text, LoRA, slot, sub-blocks, ADetailer texts and bans.
  - With several words, all of them must be found.
  - Name matches come first.
- Quick filters (you can mix them with words):
  - `:off` (or `:inactive`), `:on` (or `:active`)
  - `:thumb`, `:nothumb`, `:bans`, `:subs`, `:lora`, `:ad` (has ADetailer text)
  - `:weight` (weight is not 1), `:weight>5`, `:weight<1`, `:weight=2`, `:weight>=0.5`, `:weight<=3`.
    No spaces inside. A wrong filter is searched as normal text.
- *Enable shown* / *Disable shown* change every block the browser shows now (current search + category filter).

**Weights** (below the browser, read-only)
- A chart of the `%Category` chances of one category.
- Every block with a weight other than 1 has its own slice. All other blocks share the grey slice. Click the grey
  slice to list them.
- The filter box (e.g. `>5`, `<=0.5`, `=1`) shows only the matching blocks. Their percents are still their real
  chances in the whole category. A line says how many blocks are shown and their share of the picks.

**Create from LoRA** (right column)
- Pick a LoRA file to see a draft: kind, category, Name, Text, ⚠ notes.
  ↻ reads the folder again. *(used)* means a block already uses this LoRA.
- Only local files are read, never the internet:
  - `<file>.civitai.info` (from Civitai Helper): name, kind tags, trigger words
  - Forge's `<file>.json`: activation text, preferred weight
  - the training tags in the file header (only when there are no trigger words)
  - the preview image (→ Thumbnail)
- *Put into form* fills the form with a NEW block. A changed form is saved first, like with *New*.
  - Each trigger entry gets its own line. The LoRA field gets `<lora:file:weight>`. No sub-blocks.
- Nothing is saved until you press Save.
- While the form has an unsaved draft (⚙ line), you cannot open another block, press *New* or Put again.
  Save keeps the draft. *Reload* throws it away.

**LoRA drafts** (top of that box)
- LoRA files that no block uses wait here.
- They are searched only at Forge start, when the tab opens, on Refresh and on ↻.
- The first search asks once: *Add them as drafts* or *Only LoRAs added from now on*.
  To get this question back: *Ask the first-scan question again*.
- Click a tile to see the draft, then *Put into form*. *Open next* opens the newest draft.
- *Dismiss* hides the selected LoRA. *Dismiss all shown* hides all listed drafts.
  *Show dismissed* + *Restore* bring one back.
- LoRAs without `.civitai.info` wait under *Waiting for info*. They are not counted in the tab title's number.
- A LoRA leaves this list once a saved block uses it.
- The list is stored in `data/lora_drafts.json`, never in blocks.json.

**Civitai buttons** (under the LoRA box)
- One button for each LoRA the form uses (unsaved changes count too).
- The button opens the LoRA's Civitai page (from `.civitai.info`). Without that file, it opens a Civitai search
  for the file name.
- A disabled button means there is no such LoRA file.
- Nothing is sent until you click.
"""
