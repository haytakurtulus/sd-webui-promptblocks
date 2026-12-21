# SD PromptBlocks

Reusable, modular prompt blocks for **Stable Diffusion WebUI Forge** and **Forge Neo**.

![A prompt made only of %Category blocks, its random preview and the generated batch](assets/hero.webp)
*A prompt made only of `%Category` calls: every image of the batch gets its own random picks.*

Save prompt fragments (tags, LoRAs, ADetailer texts) as named blocks grouped in categories, then call them
in the prompt with a short syntax. An autocomplete popup, thumbnails and an in-UI editor replace
hand-edited wildcard `.txt` files.

```
~Quality, ~Samurai, %PBackground, %PAmbiance
```
→ the `Quality` and `Samurai` blocks' text (plus their sub-blocks and LoRA), one random active block of the
`PBackground` and one of the `PAmbiance` category, in the order written.

![Autocomplete popup in the prompt box](assets/popup.webp)
*Type `~` or `%` in a prompt box: the popup lists matching blocks (with thumbnails) or categories (with their block counts) and shows what the highlighted item contains.*

![PromptBlocks management tab](assets/tab.webp)
*The PromptBlocks tab: block browser with search and thumbnails, the Weights chart, the block form with sub-blocks, and Create from LoRA.*

![A block drafted from a LoRA file](assets/from-lora.webp)
*Create from LoRA: the draft is put into the form for you to check; nothing is saved until you press Save.*

<p align="center">
  <img src="assets/example-knight.webp" width="49%" alt="Example image: a kneeling knight and a giant crow">
  <img src="assets/example-storm.webp" width="49%" alt="Example image: a cloaked mage on a cliff under a lightning storm">
</p>
<p align="center"><em>Example images made with PromptBlocks prompts.</em></p>

### New: Forge Couple scenes

One block can hold a whole scene: a background line and one line per region. The block switches
[Forge Couple](https://github.com/Haoming02/sd-forge-couple) on by itself.

![A scene block in the PromptBlocks tab with its Forge Couple panel](assets/couple-panel.webp)
*A scene block: three lines in the Text box (background, left, right) and its own Forge Couple settings on the left.*

<p align="center">
  <img src="assets/couple-fire-ice.webp" width="32%" alt="Example image: one queen, left half fire, right half ice">
  <img src="assets/couple-dark-knight.webp" width="32%" alt="Example image: a dark knight between a burning castle and a moonlit graveyard">
  <img src="assets/couple-sea-sky.webp" width="32%" alt="Example image: a crystal castle at sunset above glowing underwater ruins">
</p>
<p align="center"><em>Made with Forge Couple scene blocks. 18 scenes like these come with the first start, in the <code>PCouple</code> category.</em></p>

## Features

- **Prompt syntax**
  - `~name` – insert a block.
  - `%Category` – insert one random active block of a category (weighted).
  - `%Category?30` – the same, but only with a 30% chance (otherwise nothing is inserted). The chance is a
    whole number 0–100: `?0` never inserts, `?100` always does unless the picked block's slot is already
    taken. A malformed number (`?05`, `?150`, `?30.5`) is left in the prompt as written and the preview warns.
  - `~name.sub` – insert only one sub-block; `~name*slot` – one random sub-block from a slot.
  - Blocks can reference other blocks (nesting depth limit 5).
- **Sub-blocks** (up to 6 per block) with modes *Include* / *Exclude* / *Random* (with a % chance) and
  *slots* (at most one sub-block per slot).
- **Autocomplete popup** in the txt2img / img2img prompt and negative prompt boxes (and in the tab's Text,
  sub-block and Bans boxes): opens on `~` / `%`, shows thumbnails and the highlighted block's content,
  keyboard and mouse.
- **Preview** of one example expansion, with warnings for unknown names, all-inactive categories, bans and
  malformed `?NN` chances. With Forge Couple regions it shows the *Background* and *Region 1…n* lines and the
  occupied slots per region.
- **Reproducible randomness**: a separate *Block seed* (🎲 for a new random one). Every random decision is
  keyed by the Block seed and its place in the prompt, so editing one part of the prompt mostly leaves the
  picks of the other parts alone. The positive prompt, the negative prompt and each ADetailer text draw
  independently; the hires pass uses the same picks as the main pass. The template, each image's own seed,
  its picks and `PromptBlocks rng: 2` (the randomness engine version) are written to the image infotext, and
  *Pin last picks* turns the random picks of the last image into fixed `~name` calls (with the same Block
  seed, nested random choices stay the same too). Images made with an older version do not get their random
  picks back from their Block seed (their expanded prompt is still in the infotext).
- **Bans**: a block can forbid other blocks or whole categories in the same prompt. A banned `%Category`
  pick is redrawn from the rest of the category, a banned `~name` call is left out; when blocks ban each
  other, the one written first wins, and a block used inside another block never removes the block it
  comes from.
- **LoRA per block**, added once per prompt; optional **ADetailer** text per block and tab, and
  *Keep main LoRAs in ADetailer* to avoid a second LoRA merge.
- **Forge Couple regions** (Basic mode; turn on *Forge Couple integration* in *Settings → PromptBlocks*):
  every Couple line of the prompt gets its own picks, slots and bans, and the background line's apply to
  every region. Region lines can also come from blocks: a block whose text has several lines (e.g. a pose
  with one line per character) creates those regions itself, so `%PPose` can carry the whole composition.
  Block texts split exactly like the prompt: only at Couple's active *Separator*. With Couple's default
  separator (a new line) every new line in a block text starts a region line; with another separator (e.g.
  `COUPLE` or `---`) new lines in block texts are plain text and only that separator starts a region line.
  - **Per-block Couple switch**: a block can switch Forge Couple *On* (Basic mode, with its own Tile
    Direction / Global Effect / weight) or *Off* for the Generate that uses it, e.g. a two-character pose. The
    *Forge Couple* panel (under the block browser's Search when shown) appears for the categories listed in
    *Categories with Forge Couple settings* (*Settings → PromptBlocks*); a prompt with its own Couple lines is
    left alone.
  - **Limits**: Basic mode only (in Advanced / Mask mode blocks are picked once for the whole prompt and nothing
    is matched to the drawn masks); regions are independent (the same block can be picked in two regions); with
    Batch size > 1 Couple uses only the first prompt for its regions. The tab's *How it works* lists them all.
- **ADetailer per region / per face**: with Couple Horizontal and a face / person ADetailer model, each
  region's block ADetailer texts go to their own `[SEP]` part (part *k* = *k*-th face from the left); an
  empty ADetailer prompt becomes one automatic prompt per face (background line + that region's line,
  without `1girl`-style subject counts). Set *Settings → ADetailer → Sort bounding boxes by* to *Position (left
  to right)*; with another value faces can get the wrong character's text (the preview and the console warn).
- **Works with Booru Tag Autocomplete**: its tag list is hidden while the PromptBlocks popup is open, and
  the tab's Text and sub-block boxes get its tag completion.
- **Create blocks from LoRAs**: pick a LoRA file and the extension drafts a block from what it finds locally
  (Civitai Helper `.civitai.info`, Forge's LoRA metadata `.json`, the training tags in the file header, the
  preview image): name, category, trigger words, LoRA tag and thumbnail. Nothing is saved until
  you press *Save*. A **LoRA inbox** lists LoRAs no block uses yet as drafts to open one after another or dismiss.
  No network requests.
- **Civitai buttons**: one button per LoRA the block uses opens its Civitai page (or a Civitai search when the
  page is unknown); the link is only opened when you click it.
- **Management tab**: block browser with content search and quick filters (`:off`, `:nothumb`, `:bans`,
  `:weight>2`, …), thumbnails, a *Weights* chart of each category's pick chances, a form with auto-save
  (the line above it shows which block you are *Editing*), duplicate / rename (updates references) / delete with
  warnings, rename category, *Check all blocks* (health report), automatic backups with restore.

## Requirements

- Stable Diffusion WebUI **Forge** (tested on `f2.0.1v1.10.1-previous-669-gdfdcbab6`, Gradio 4.40, Python 3.10).
- Or **Forge Neo** (tested on Neo 2.33.1, Gradio 4.40, Python 3.13).
- Not supported: AUTOMATIC1111 (Gradio 3), ComfyUI.
- Optional: [ADetailer](https://github.com/Bing-su/adetailer) for the ADetailer features,
  [Forge Couple](https://github.com/Haoming02/sd-forge-couple) (Basic mode) for regions,
  [Booru Tag Autocomplete](https://github.com/DominikDoom/a1111-sd-webui-tagcomplete) for tag completion.

## Installation

1. In Forge or Forge Neo: **Extensions → Install from URL**, paste this repository's URL, press **Install**.
   (Or clone it into the WebUI's `extensions/` folder.)
2. Restart the WebUI.
3. On the first start the extension creates `data/blocks.json` with 47 example blocks in 12 categories
   (with a few thumbnails, sub-blocks, slots, bans, ADetailer texts and 18 Forge Couple scenes in
   `PCouple`: these need Forge Couple and *Settings → PromptBlocks → Forge Couple integration* (off by
   default); try `%PCouple` with `~NegBase` as the negative prompt). Open the **PromptBlocks** tab
   to edit or delete them, or type `~` in a prompt box.

## Your data

Everything you create stays in the extension's `data/` folder (`blocks.json`, `thumbs/`, `backups/`,
`lora_drafts.json` for the LoRA inbox). The extension never writes into your LoRA folder.
These files are ignored by git, so updating the extension never overwrites them.
A backup of `blocks.json` is written before every save (the newest 20 are kept). If `blocks.json` ever
becomes unreadable, the tab says so and is never overwritten; restore a copy under *More actions → Backups*.

## Development

- Unit tests (pure Python, no WebUI needed): `python -m pytest` in the extension folder.
- `devtools/browser/`: headless-Chrome scenarios for the tab and the JavaScript
  (run with Forge's own Python, see its README).

## License

[MIT](LICENSE)
